"""The Cuprum API reference generator: parsing, grouping, and drift checks.

``scripts/cuprum_api_parser.py`` reads a package's exports from source, and
``scripts/build_cuprum_api_data.py`` groups them into the site's reference
pages. These tests build a small package in a temporary directory, shaped like
the patterns Cuprum uses (re-exports through subpackages, a submodule export,
a ``NewType``, an alias, dataclasses, enums, properties, and overloads), and
check what the generator makes of each.
"""

from __future__ import annotations

import shutil
import string
import subprocess
import tempfile
import textwrap
import typing as typ
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts import build_cuprum_api_data as builder
from scripts.cuprum_api_corrections import (
    CORRECTED_RELEASE,
    Correction,
    CorrectionExpiredError,
    apply_corrections,
)
from scripts.cuprum_api_parser import (
    SECTION_NAMES,
    ApiSourceError,
    Docstring,
    Field,
    load_api,
    parse_docstring,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path as PathType

PACKAGE = {
    "__init__.py": '''
        """A fixture package."""
        from pkg import sh
        from pkg.core import Colour, Handle, Settings, run
        from pkg.types import Name
        from .context import current, get_current

        __all__ = [
            "Colour",
            "Handle",
            "Name",
            "Settings",
            "current",
            "get_current",
            "run",
            "sh",
        ]
    ''',
    "types.py": """
        import typing as typ

        Name = typ.NewType("Name", str)
    """,
    "core.py": '''
        import dataclasses as dc
        import enum
        import typing as typ


        class Colour(enum.StrEnum):
            """The colours."""

            RED = "red"
            """Stop."""


        class _Startable:
            """A private mixin whose public method the subclass inherits."""

            def start(self) -> int:
                """Start it."""
                return 1

            def _hidden(self) -> None:
                """Not documented either."""


        class _Left(_Startable):
            """One side of a diamond, inheriting ``start`` unchanged."""

            def left(self) -> None:
                """Only on the left."""


        class _Right(_Startable):
            """The other side, overriding ``start``."""

            def start(self) -> int:
                """Start it from the right."""
                return 2


        class _Generic[T](_Right):
            """A generic base, used subscripted by its subclass."""

            def detach(self) -> None:
                """Release it."""


        class Handle(_Left, _Generic["Handle"], dict):
            """A diamond with a subscripted base and an external one."""

            def own(self) -> None:
                """Defined on the class itself."""


        @dc.dataclass(frozen=True)
        class Settings(_Startable):
            """Run settings.

            Attributes
            ----------
            depth : int
                How deep.
            """

            depth: int = 3
            label: str | None = None
            REGISTRY: typ.ClassVar[dict[str, int]] = {}

            @property
            def doubled(self) -> int:
                """Twice the depth."""
                return self.depth * 2

            @typ.overload
            def scale(self, by: int) -> int: ...
            @typ.overload
            def scale(self, by: float) -> float: ...
            def scale(self, by):
                """Scale the depth."""
                return self.depth * by

            def _private(self) -> None:
                """Not documented."""


        def run(program: str, *, timeout: float | None = None) -> int:
            """Run ``program`` and return its exit code.

            Uses :class:`Settings` for the depth.

            Parameters
            ----------
            program : str
                What to run.
            timeout : float | None
                Seconds to wait.

            Returns
            -------
            int
                The exit code.

            Raises
            ------
            TimeoutError
                If it takes too long.

            Examples
            --------
            >>> run("true")
            0
            """
            return 0
    ''',
    "context/__init__.py": """
        from .state import current, get_current

        __all__ = ["current", "get_current"]
    """,
    "context/state.py": '''
        def current() -> str:
            """Return the current context."""
            return "root"


        get_current = current
    ''',
    "sh.py": '''
        """Command construction."""

        __all__ = ["Settings", "make"]

        from pkg.core import Settings


        def make(name: str) -> str:
            """Build a command called ``name``."""
            return name
    ''',
}


def _write_package(root: PathType) -> PathType:
    """Write the fixture package under ``root`` and return ``root``."""
    for relative, source in PACKAGE.items():
        path = root / "pkg" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source).lstrip(), encoding="utf-8")
    return root


def _git(*args: str) -> None:
    """Run git, resolved on ``PATH``, for a fixture repository."""
    git = shutil.which("git")
    assert git is not None, "git is required to build the fixture repository"
    subprocess.run([git, *args], check=True)  # noqa: S603 - fixed argv over a temporary directory


@pytest.fixture
def api(tmp_path: PathType) -> dict[str, typ.Any]:
    """Return the fixture package's entries, keyed by exported name."""
    return {entry.name: entry for entry in load_api(_write_package(tmp_path), "pkg")}


def test_every_export_resolves_through_its_re_exports(api: dict[str, typ.Any]) -> None:
    """Names re-exported through subpackages resolve to their defining module."""
    assert set(api) == {
        "Colour",
        "Handle",
        "Name",
        "Settings",
        "current",
        "get_current",
        "run",
        "sh",
    }
    assert api["current"].module == "pkg.context.state"
    assert api["run"].path == "pkg/core.py"


def test_kinds_distinguish_new_types_aliases_and_modules(
    api: dict[str, typ.Any],
) -> None:
    """A NewType, an alias of another export, and a submodule each say so."""
    assert api["Name"].kind == "new type"
    assert api["get_current"].kind == "alias"
    assert api["get_current"].signature == " = current"
    assert api["sh"].kind == "module"


def test_a_module_lists_only_what_the_package_does_not_re_export(
    api: dict[str, typ.Any],
) -> None:
    """``sh`` exports ``Settings`` too, but that has its own entry already."""
    assert [member.name for member in api["sh"].members] == ["make"]


def test_a_dataclass_signature_comes_from_its_fields(api: dict[str, typ.Any]) -> None:
    """Class variables are left out; defaults are kept."""
    assert api["Settings"].signature == "(depth: int = 3, label: str | None = None)"


def test_class_members_keep_public_fields_properties_and_one_overload(
    api: dict[str, typ.Any],
) -> None:
    """Private methods and overload stubs are skipped; a property is marked.

    A public method inherited from a base defined in the package is listed
    after the class's own members; the base's private method is not.
    """
    members = {member.name: member.kind for member in api["Settings"].members}
    assert members == {
        "depth": "field",
        "label": "field",
        "doubled": "property",
        "scale": "method",
        "start": "method",
    }
    assert [member.name for member in api["Settings"].members][-1] == "start"
    assert api["Settings"].bases == ("_Startable",)


def test_inherited_members_follow_method_resolution_order(
    api: dict[str, typ.Any],
) -> None:
    """A diamond takes an overridden member from the class Python would.

    ``Handle(_Left, _Generic["Handle"], dict)`` inherits ``start`` from
    ``_Right`` through the subscripted base, not from ``_Startable`` through
    ``_Left``, because ``_Right`` precedes ``_Startable`` in the method
    resolution order. The class's own members come first, each inherited
    name is listed once, and the external base contributes nothing.
    """
    members = api["Handle"].members
    assert [member.name for member in members] == ["own", "left", "detach", "start"]
    start = next(member for member in members if member.name == "start")
    assert start.doc.summary == "Start it from the right."
    assert api["Handle"].bases == ("_Left", "_Generic['Handle']", "dict")


def test_an_unreadable_base_module_fails_the_build(tmp_path: PathType) -> None:
    """A base whose module cannot be read is an error, not a silent skip.

    Only a base outside the package, or one that is not a class, is skipped;
    a module the package names but the checkout cannot parse would otherwise
    leave an entry quietly missing the members it inherits.
    """
    root = _write_package(tmp_path)
    core = root / "pkg" / "core.py"
    core.write_text(
        core.read_text(encoding="utf-8").replace(
            "class _Startable:",
            "from pkg.broken import _Elsewhere\n\nclass _Startable(_Elsewhere):",
        ),
        encoding="utf-8",
    )
    (root / "pkg" / "broken.py").write_text("class _Elsewhere(:\n", encoding="utf-8")
    with pytest.raises(ApiSourceError, match="broken"):
        load_api(root, "pkg")


def _single_module_package(root: PathType, source: str) -> dict[str, typ.Any]:
    """Write ``source`` as a one-module package under ``root`` and load it."""
    package = root / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return {entry.name: entry for entry in load_api(root, "pkg")}


def test_an_inconsistent_hierarchy_falls_back_to_depth_first_order(
    tmp_path: PathType,
) -> None:
    """A hierarchy C3 cannot order is still documented, each name once.

    ``A(X, Y)`` and ``B(Y, X)`` disagree about ``X`` and ``Y``, so Python
    would refuse ``C(A, B)``. The parser keeps the part C3 did order, ``A``
    then ``B``, and appends the rest depth-first in base order, so ``X``
    precedes ``Y`` and a name both define is taken from ``X``.
    """
    api = _single_module_package(
        tmp_path,
        '''
        __all__ = ["C"]


        class X:
            def shared(self) -> None:
                """shared on X."""

            def x_only(self) -> None:
                """Only X."""


        class Y:
            def shared(self) -> None:
                """shared on Y."""

            def y_only(self) -> None:
                """Only Y."""


        class A(X, Y):
            def a_only(self) -> None:
                """Only A."""


        class B(Y, X):
            def b_only(self) -> None:
                """Only B."""


        class C(A, B):
            """The class Python would refuse."""

            def own(self) -> None:
                """Own."""
        ''',
    )
    members = api["C"].members
    assert [m.name for m in members] == [
        "own",
        "a_only",
        "b_only",
        "shared",
        "x_only",
        "y_only",
    ], "members must follow the C3 prefix, then depth-first base order, each once"
    assert (
        next(m for m in members if m.name == "shared").doc.summary == "shared on X."
    ), "a name both X and Y define must be taken from X, the earlier base"


@pytest.mark.parametrize(
    ("base", "preamble"),
    [
        pytest.param("Missing", "", id="unresolved-name"),
        pytest.param("other.Thing", "import other", id="dotted-expression"),
        pytest.param("make_base()", "", id="call-expression"),
        pytest.param("Alias", "Alias = _Mixin", id="non-class-alias"),
        pytest.param("make_base", "", id="function"),
    ],
)
def test_a_base_the_parser_cannot_follow_is_skipped(
    tmp_path: PathType, base: str, preamble: str
) -> None:
    """A base that is not an in-package class contributes nothing.

    An undefined name, a dotted or call expression, an alias assignment, and
    a function are all skipped without failing the build, while the public
    members of the in-package mixin beside them are still listed.
    """
    api = _single_module_package(
        tmp_path,
        f'''
        __all__ = ["Child"]
        {preamble}


        def make_base() -> type:
            """Build a base."""
            return object


        class _Mixin:
            def mixed(self) -> None:
                """From the mixin."""


        class Child({base}, _Mixin):
            """Inherits from something the parser cannot follow."""

            def own(self) -> None:
                """Own."""
        ''',
    )
    assert [m.name for m in api["Child"].members] == ["own", "mixed"], (
        f"base {base!r} must be skipped while the in-package mixin is still listed"
    )


_METHOD_NAMES = ("alpha", "beta", "gamma")


@st.composite
def _hierarchies(draw: st.DrawFn) -> list[tuple[str, list[str], list[str]]]:
    """Draw a small class hierarchy as ``(name, bases, methods)`` triples.

    Each class may inherit from any earlier class, so the graph is acyclic,
    and Python's own ``__mro__`` of the executed module is the oracle.
    """
    count = draw(st.integers(min_value=1, max_value=5))
    classes: list[tuple[str, list[str], list[str]]] = []
    for index in range(count):
        name = f"K{index}"
        earlier = [previous for previous, _, _ in classes]
        bases = (
            draw(st.lists(st.sampled_from(earlier), unique=True, max_size=3))
            if earlier
            else []
        )
        methods = draw(
            st.lists(st.sampled_from(_METHOD_NAMES), unique=True, max_size=3)
        )
        classes.append((name, bases, methods))
    return classes


def _hierarchy_source(classes: list[tuple[str, list[str], list[str]]]) -> str:
    """Render the drawn hierarchy as a module, exporting every class."""
    lines = ["__all__ = [" + ", ".join(f'"{name}"' for name, _, _ in classes) + "]", ""]
    for name, bases, methods in classes:
        lines.append(f"class {name}({', '.join(bases)}):")
        lines.append(f'    """{name}."""')
        for method in methods:
            lines.append(f"    def {method}(self) -> None:")
            lines.append(f'        """{method} on {name}."""')
        lines.append("")
    return "\n".join(lines)


@given(_hierarchies())
@settings(max_examples=40, deadline=None)
def test_inherited_members_match_the_interpreter(
    classes: list[tuple[str, list[str], list[str]]],
) -> None:
    """The parser lists what ``__mro__`` would, once each, in that order.

    The module is executed to obtain Python's own method resolution order;
    a hierarchy Python refuses is skipped, since the parser's fallback for it
    is documented as best effort rather than as Python's order.
    """
    source = _hierarchy_source(classes)
    namespace: dict[str, typ.Any] = {}
    try:
        exec(source, namespace)  # noqa: S102 - generated class declarations only
    except TypeError:
        return
    with tempfile.TemporaryDirectory() as directory:
        package = Path(directory) / "pkg"
        package.mkdir()
        (package / "__init__.py").write_text(source, encoding="utf-8")
        entries = {entry.name: entry for entry in load_api(Path(directory), "pkg")}
    for name, _, _ in classes:
        expected: list[tuple[str, str]] = []
        for ancestor in namespace[name].__mro__[:-1]:
            for method in vars(ancestor):
                if method in _METHOD_NAMES and method not in {m for m, _ in expected}:
                    expected.append((method, f"{method} on {ancestor.__name__}."))
        assert [(m.name, m.doc.summary) for m in entries[name].members] == expected


def test_enumeration_members_carry_their_docstrings(api: dict[str, typ.Any]) -> None:
    """An enum member's trailing string literal documents it."""
    (red,) = api["Colour"].members
    assert (red.name, red.kind, red.doc.summary) == ("RED", "member", "Stop.")


def test_numpy_sections_are_parsed(api: dict[str, typ.Any]) -> None:
    """Parameters, Returns, Raises, and Examples are all recovered."""
    doc = api["run"].doc
    assert doc.summary == "Run ``program`` and return its exit code."
    assert doc.body == ("Uses :class:`Settings` for the depth.",)
    assert [(f.name, f.type) for f in doc.fields["Parameters"]] == [
        ("program", "str"),
        ("timeout", "float | None"),
    ]
    assert doc.fields["Returns"][0].type == "int"
    assert doc.fields["Raises"][0].name == "TimeoutError"
    assert doc.examples == '>>> run("true")\n0'


def test_a_missing_docstring_parses_as_empty() -> None:
    """Undocumented names still render, with an empty summary."""
    assert parse_docstring(None).summary == ""


def test_a_name_imported_from_outside_the_package_is_refused(
    tmp_path: PathType,
) -> None:
    """The reference documents the package's own definitions only."""
    root = _write_package(tmp_path)
    init = root / "pkg" / "__init__.py"
    init.write_text('from os import path\n__all__ = ["path"]\n', encoding="utf-8")
    with pytest.raises(ApiSourceError, match="outside the package"):
        load_api(root, "pkg")


def test_inline_markup_becomes_code_and_links() -> None:
    """Literals and references render as code, and known names link.

    A link names the page that holds the entry, so a reference across groups
    resolves rather than pointing at a fragment the current page lacks.
    """
    html = builder.inline_html(
        "Use ``a < b`` with :class:`SafeCmd` or `x`; see :meth:`ExecEvent.phase`.",
        {"SafeCmd": "commands", "ExecEvent": "observation"},
    )
    assert html == (
        "Use <code>a &lt; b</code> with "
        '<a href="/cuprum/docs/api/commands/#SafeCmd"><code>SafeCmd</code></a> '
        "or <code>x</code>; see "
        '<a href="/cuprum/docs/api/observation/#ExecEvent">'
        "<code>ExecEvent.phase</code></a>."
    )


def test_a_module_reference_links_by_its_dotted_name() -> None:
    """A ``:mod:`` reference is known by its full name, not its last segment.

    The label is still the short name, so the link reads as the module does
    in prose, while the anchor is the dotted name the module entry carries.
    """
    html = builder.inline_html(
        "See :mod:`cuprum.events` and :mod:`~cuprum.sinks`; not :mod:`cuprum.other`.",
        {"cuprum.events": "observation", "cuprum.sinks": "adapters"},
    )
    assert html == (
        'See <a href="/cuprum/docs/api/observation/#cuprum.events">'
        "<code>events</code></a> and "
        '<a href="/cuprum/docs/api/adapters/#cuprum.sinks"><code>sinks</code></a>; '
        "not <code>other</code>."
    )


def test_a_qualified_reference_links_to_its_owner() -> None:
    """A member links to its class, and a module-qualified name to its module.

    The role regex drops a leading tilde, so ``~SafeCmd.run`` reaches the
    renderer as ``SafeCmd.run`` and links by its head with the full label. A
    package-qualified name is labelled by its last segment; when that is not
    an entry, the link falls back to the module it is read from, and a name
    whose module is not an entry either stays plain code.
    """
    html = builder.inline_html(
        "Call :meth:`~SafeCmd.run`, see :func:`cuprum.builders.safe_path`, "
        "not :func:`cuprum.other.thing`.",
        {"SafeCmd": "commands", "builders": "commands"},
    )
    assert html == (
        'Call <a href="/cuprum/docs/api/commands/#SafeCmd">'
        "<code>SafeCmd.run</code></a>, "
        'see <a href="/cuprum/docs/api/commands/#builders"><code>safe_path</code></a>, '
        "not <code>thing</code>."
    )


def test_long_declarations_are_set_one_parameter_to_a_line() -> None:
    """Annotated defaults are spaced, and a long list wraps."""
    short = builder.display_line(
        "function", "make", "(program: Program, *, catalogue: Cat=DEFAULT)"
    )
    assert short == "def make(program: Program, *, catalogue: Cat = DEFAULT)"
    long = builder.display_line(
        "class",
        "Options",
        "(" + ", ".join(f"option_{i}: int=0" for i in range(6)) + ")",
    )
    assert long.splitlines()[0] == "class Options("
    assert long.splitlines()[1] == "    option_0: int = 0,"
    assert long.splitlines()[-1] == ")"


def test_a_module_is_shown_as_its_import() -> None:
    """A module's declaration is the import that reaches it."""
    assert builder.display_line("module", "sh", "") == "from cuprum import sh"


def test_grouping_refuses_an_unplaced_or_stale_name(
    api: dict[str, typ.Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name Cuprum adds, or one it drops, stops the build."""
    monkeypatch.setattr(
        builder,
        "GROUPS",
        ({"slug": "all", "title": "All", "lede": "", "names": ("run", "gone")},),
    )
    with pytest.raises(builder.GroupingError) as excinfo:
        builder.group_entries(list(api.values()))
    message = str(excinfo.value)
    assert (
        "unplaced ['Colour', 'Handle', 'Name', 'Settings', 'current', "
        "'get_current', 'sh']" in message
    )
    assert "no longer exported ['gone']" in message


def _pages_config(path: PathType, release: str) -> PathType:
    """Write a site configuration documenting Cuprum ``release`` at ``path``."""
    path.write_text(
        f'sites:\n  cuprum:\n    template_vars:\n      cuprum_pypi: "{release}"\n',
        encoding="utf-8",
    )
    return path


def test_check_mode_reports_drift(
    tmp_path: PathType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--check`` passes on fresh output and fails once the file differs."""
    root = _write_package(tmp_path / "src")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "pkg"\nversion = "1.0"\n', encoding="utf-8"
    )
    _git("init", "-q", str(root))
    _git("-C", str(root), "add", "-A")
    _git(
        "-C",
        str(root),
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit",
        "-q",
        "-m",
        "fixture",
    )
    monkeypatch.setattr(
        builder,
        "GROUPS",
        (
            {
                "slug": "all",
                "title": "All",
                "lede": "Everything.",
                "names": (
                    "Colour",
                    "Handle",
                    "Name",
                    "Settings",
                    "current",
                    "get_current",
                    "run",
                    "sh",
                ),
            },
        ),
    )
    monkeypatch.setattr(
        builder, "load_api", lambda path, _package, _extra=(): load_api(path, "pkg")
    )
    # Cuprum's docstring corrections belong to its release, not this fixture.
    monkeypatch.setattr(builder, "apply_corrections", lambda entries, _: entries)
    output = tmp_path / "api.jinja"
    pages = _pages_config(tmp_path / "pages.yaml", "1.0")
    args = [
        "--cuprum-root",
        str(root),
        "--output",
        str(output),
        "--pages-config",
        str(pages),
    ]
    assert builder.main(args) == 0
    assert "{% set api_groups = " in output.read_text(encoding="utf-8")
    assert builder.main([*args, "--check"]) == 0
    output.write_text(output.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert builder.main([*args, "--check"]) == 1
    written = output.read_text(encoding="utf-8")
    _pages_config(pages, "1.1")
    with pytest.raises(builder.ReleaseMismatchError, match=r"documents 1\.1"):
        builder.main(args)
    assert output.read_text(encoding="utf-8") == written, "a refused run wrote"


def test_an_extra_module_lists_what_the_package_does_not_export(
    tmp_path: PathType,
) -> None:
    """A public submodule outside ``__all__`` is documented by its dotted name."""
    entries = load_api(_write_package(tmp_path), "pkg", ("pkg.sh",))
    module = entries[-1]
    assert (module.name, module.kind) == ("pkg.sh", "module")
    assert [member.name for member in module.members] == ["make"]
    assert builder.display_line("module", "pkg.sh", "") == "from pkg import sh"


def test_a_bare_field_header_and_section_prose_are_told_apart() -> None:
    """``name:`` is a field; an unindented sentence is prose about the section."""
    text = "\n".join(
        [
            "Summary.",
            "",
            "Attributes",
            "----------",
            "phase:",
            "    The phase.",
            "",
            "New fields are appended at the end.",
            "",
            "Example",
            "-------",
            ">>> 1",
            "1",
        ]
    )
    doc = parse_docstring(text)
    assert [(f.name, f.description) for f in doc.fields["Attributes"]] == [
        ("phase", "The phase.")
    ]
    assert doc.texts["Attributes"] == ("New fields are appended at the end.",)
    assert doc.examples == ">>> 1\n1"


#: The groups the fixture package's exported names fit into, for a run of
#: :func:`scripts.build_cuprum_api_data.main` that reaches rendering.
_FIXTURE_GROUPS = (
    {
        "slug": "all",
        "title": "All",
        "lede": "Everything.",
        "names": (
            "Colour",
            "Handle",
            "Name",
            "Settings",
            "current",
            "get_current",
            "run",
            "sh",
        ),
    },
)


def _fixture_checkout(tmp_path: PathType, version: str) -> tuple[PathType, PathType]:
    """Write the fixture package as a committed checkout of ``version``.

    ``source_identity`` credits what it reads to ``HEAD`` and refuses a dirty
    tree, so the package and its ``pyproject.toml`` are committed. The output
    path returned beside the root sits outside the checkout, so writing it
    cannot dirty the tree the run has already checked.
    """
    root = _write_package(tmp_path / "src")
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "pkg"\nversion = "{version}"\n', encoding="utf-8"
    )
    _git("init", "-q", str(root))
    _git("-C", str(root), "add", "-A")
    _git(
        "-C",
        str(root),
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit",
        "-q",
        "-m",
        "fixture",
    )
    return root, tmp_path / "api.jinja"


def _fixture_args(root: PathType, output: PathType, release: str) -> list[str]:
    """Return ``main``'s arguments for the fixture checkout and release."""
    return [
        "--cuprum-root",
        str(root),
        "--output",
        str(output),
        "--pages-config",
        str(_pages_config(root.parent / "pages.yaml", release)),
    ]


def test_main_refuses_a_release_the_corrections_were_not_written_for(
    tmp_path: PathType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real corrections stop the build before any mismatch is checked.

    :func:`~scripts.build_cuprum_api_data.main` calls the corrections it
    imports, so this test leaves that import alone. The fixture package's
    docstrings match no correction, but the release check runs first, so a
    release the corrections were not written for fails before that matters.
    """
    root, output = _fixture_checkout(tmp_path, "0.2.0b4")
    monkeypatch.setattr(builder, "GROUPS", _FIXTURE_GROUPS)
    monkeypatch.setattr(
        builder, "load_api", lambda path, _package, _extra=(): load_api(path, "pkg")
    )
    with pytest.raises(CorrectionExpiredError, match=CORRECTED_RELEASE):
        builder.main(_fixture_args(root, output, "0.2.0b4"))
    assert not output.exists(), "a refused run wrote output"


def test_main_renders_a_correction_supplied_to_the_real_apply_corrections(
    tmp_path: PathType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The corrections ``main`` applies reach the rendered output.

    The real :func:`~scripts.cuprum_api_corrections.apply_corrections` runs,
    given this package's own :class:`Correction` through a wrapper, so the
    release gate and the replacement are both exercised as the build wires
    them.
    """
    root, output = _fixture_checkout(tmp_path, CORRECTED_RELEASE)
    monkeypatch.setattr(builder, "GROUPS", _FIXTURE_GROUPS)
    monkeypatch.setattr(
        builder, "load_api", lambda path, _package, _extra=(): load_api(path, "pkg")
    )
    correction = Correction("run", None, "What to run.", "What to run instead.")
    monkeypatch.setattr(
        builder,
        "apply_corrections",
        lambda entries, release: apply_corrections(
            entries, release, corrections=[correction]
        ),
    )
    assert builder.main(_fixture_args(root, output, CORRECTED_RELEASE)) == 0, (
        "a run documented at the corrected release should have generated the data"
    )
    rendered = output.read_text(encoding="utf-8")
    assert "What to run instead." in rendered, (
        "the supplied correction's replacement text is missing from the output"
    )
    assert "What to run." not in rendered, (
        "the passage the correction replaces is still in the output"
    )


def _write_module(root: PathType, relative: str, source: str) -> None:
    """Overwrite or add ``relative`` in the fixture package under ``root``."""
    path = root / "pkg" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(source).lstrip(), encoding="utf-8")


def test_a_computed_all_is_refused(tmp_path: PathType) -> None:
    """Only a literal ``__all__`` is read; a computed one cannot be trusted."""
    root = _write_package(tmp_path)
    _write_module(
        root,
        "__init__.py",
        """
        def list_of_names() -> list[str]:
            return ["run"]

        __all__ = list_of_names()
        """,
    )
    with pytest.raises(ApiSourceError, match="declares no literal __all__"):
        load_api(root, "pkg")


def test_an_extra_module_without_source_is_refused(tmp_path: PathType) -> None:
    """A configured submodule that has no file under the package stops the load."""
    root = _write_package(tmp_path)
    with pytest.raises(ApiSourceError, match=r"no source for module 'pkg\.absent'"):
        load_api(root, "pkg", ("pkg.absent",))


def test_an_import_cycle_is_reported(tmp_path: PathType) -> None:
    """Two modules that import a name from each other name the cycle."""
    root = _write_package(tmp_path)
    _write_module(root, "__init__.py", 'from .a import loop\n__all__ = ["loop"]\n')
    _write_module(root, "a.py", "from .b import loop\n")
    _write_module(root, "b.py", "from .a import loop\n")
    with pytest.raises(ApiSourceError, match="import cycle while resolving 'loop'"):
        load_api(root, "pkg")


def test_an_exported_name_with_no_definition_is_refused(tmp_path: PathType) -> None:
    """A name in ``__all__`` that nothing defines or imports stops the load."""
    root = _write_package(tmp_path)
    _write_module(root, "__init__.py", '__all__ = ["ghost"]\n')
    with pytest.raises(
        ApiSourceError, match=r"cannot find a definition of 'ghost' in pkg$"
    ):
        load_api(root, "pkg")


def test_a_missing_import_reports_the_name_not_a_submodule(
    tmp_path: PathType,
) -> None:
    """The submodule fallback does not mask why an imported name failed.

    ``from .helpers import missing`` names neither an attribute of
    ``helpers`` nor a ``helpers.missing`` submodule. The error must say the
    definition is missing, not that ``pkg.helpers.missing`` has no source.
    """
    root = _write_package(tmp_path)
    _write_module(
        root, "__init__.py", 'from .helpers import missing\n__all__ = ["missing"]\n'
    )
    _write_module(root, "helpers.py", "def present() -> None:\n    pass\n")
    with pytest.raises(
        ApiSourceError, match=r"cannot find a definition of 'missing' in pkg\.helpers"
    ) as excinfo:
        load_api(root, "pkg")
    assert "no source for module" not in str(excinfo.value)


def test_a_syntax_error_module_is_refused(tmp_path: PathType) -> None:
    """A module that does not parse is named in the error, not swallowed."""
    root = _write_package(tmp_path)
    _write_module(root, "broken.py", "def broken(:\n    pass\n")
    with pytest.raises(ApiSourceError, match=r"cannot parse module 'pkg\.broken'"):
        load_api(root, "pkg", ("pkg.broken",))


def test_a_non_utf8_module_is_refused(tmp_path: PathType) -> None:
    """A module that is not valid UTF-8 is refused rather than raising raw."""
    root = _write_package(tmp_path)
    (root / "pkg" / "broken.py").write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(ApiSourceError, match=r"cannot read module 'pkg\.broken'"):
        load_api(root, "pkg", ("pkg.broken",))


def test_a_relative_submodule_import_resolves_to_the_module(
    tmp_path: PathType,
) -> None:
    """``from . import sh`` names a submodule and documents it as a module."""
    root = _write_package(tmp_path)
    _write_module(root, "__init__.py", 'from . import sh\n__all__ = ["sh"]\n')
    (entry,) = load_api(root, "pkg")
    assert (entry.name, entry.kind, entry.module) == ("sh", "module", "pkg.sh")
    assert entry.doc.summary == "Command construction."
    assert [member.name for member in entry.members] == ["Settings", "make"]


# Property tests: docstrings rendered from a generated layout parse back to
# that layout. The strategies stay inside what ``parse_docstring`` supports:
# field headers are ``name : type``, ``name:``, or a bare ``name`` (a bare
# type in Returns and Yields), descriptions are indented, and prose inside a
# field section is unindented, holds more than one word per line, and forms
# one block before or after the fields. Prose on both sides of a field is
# outside that contract: the parser joins the two blocks into one paragraph.

_FIELD_SECTION_NAMES = frozenset(
    {"Parameters", "Attributes", "Returns", "Yields", "Raises", "Warns"}
)
_RETURN_SECTION_NAMES = frozenset({"Returns", "Yields"})
_WORDS = st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=8)
_NAMES = st.tuples(
    st.sampled_from(("", "", "*", "**")),
    st.from_regex(r"[a-z_][a-z0-9_]{0,11}", fullmatch=True),
).map("".join)
_TYPES = st.sampled_from(
    (
        "int",
        "str | None",
        "list[str]",
        "tuple[int, ...]",
        "typ.Any",
        "float, optional",
        "cabc.Callable[[str], None]",
        "SafeCmd",
    )
)


@st.composite
def _paragraph(draw: st.DrawFn, *, min_words: int = 1) -> tuple[list[str], str]:
    """Draw a paragraph's source lines and the single line it parses to."""
    lines = [
        " ".join(words)
        for words in draw(
            st.lists(
                st.lists(_WORDS, min_size=min_words, max_size=6),
                min_size=1,
                max_size=3,
            )
        )
    ]
    return lines, " ".join(lines)


def _stack(blocks: list[list[str]]) -> list[str]:
    """Join blocks of lines with one blank line between each pair."""
    lines: list[str] = []
    for index, block in enumerate(blocks):
        if index:
            lines.append("")
        lines.extend(block)
    return lines


@st.composite
def _field(draw: st.DrawFn, *, returns: bool) -> tuple[list[str], Field]:
    """Draw one field entry's lines and the :class:`Field` it parses to."""
    kind = draw(_TYPES)
    paragraphs = draw(st.lists(_paragraph(), max_size=2))
    body = [f"    {line}" for line in _stack([lines for lines, _ in paragraphs])]
    description = " ".join(text for _, text in paragraphs)
    if returns and draw(st.booleans()):
        return [kind, *body], Field("", kind, description)
    name = draw(_NAMES)
    form = "typed" if returns else draw(st.sampled_from(("typed", "bare", "colon")))
    header = {"typed": f"{name} : {kind}", "bare": name, "colon": f"{name}:"}[form]
    return [header, *body], Field(name, kind if form == "typed" else "", description)


@st.composite
def _field_section(
    draw: st.DrawFn, name: str
) -> tuple[list[str], tuple[Field, ...], tuple[str, ...]]:
    """Draw a field section's content, its fields, and its prose paragraphs."""
    returns = name in _RETURN_SECTION_NAMES
    entries = draw(st.lists(_field(returns=returns), max_size=4))
    field_lines: list[str] = []
    for index, (lines, _) in enumerate(entries):
        if index and draw(st.booleans()):
            field_lines.append("")
        field_lines.extend(lines)
    prose = [] if returns else draw(st.lists(_paragraph(min_words=2), max_size=2))
    prose_lines = _stack([lines for lines, _ in prose])
    blocks = [block for block in (field_lines, prose_lines) if block]
    if draw(st.booleans()):
        blocks.reverse()
    fields = tuple(field for _, field in entries)
    return _stack(blocks), fields, tuple(text for _, text in prose)


@st.composite
def _examples(draw: st.DrawFn) -> list[str]:
    """Draw doctest lines for an Examples section."""
    pairs = draw(st.lists(st.tuples(_WORDS, _WORDS), min_size=1, max_size=3))
    return [line for source, result in pairs for line in (f">>> {source}", result)]


@st.composite
def _docstrings(draw: st.DrawFn) -> tuple[str, Docstring]:
    """Draw a NumPy-style docstring and the :class:`Docstring` it describes."""
    summary_lines, summary = draw(_paragraph())
    body = draw(st.lists(_paragraph(), max_size=3))
    names = draw(st.lists(st.sampled_from(SECTION_NAMES), unique=True))
    blocks = [summary_lines, *(lines for lines, _ in body)]
    fields: dict[str, tuple[Field, ...]] = {}
    texts: dict[str, tuple[str, ...]] = {}
    examples = ""
    for name in names:
        heading = name
        if name in _FIELD_SECTION_NAMES:
            content, fields[name], prose = draw(_field_section(name))
            if prose:
                texts[name] = prose
        elif name == "Examples":
            heading = draw(st.sampled_from(("Examples", "Example")))
            content = draw(_examples())
            examples = "\n".join(content)
        else:
            paragraphs = draw(st.lists(_paragraph(), min_size=1, max_size=3))
            content = _stack([lines for lines, _ in paragraphs])
            texts[name] = tuple(text for _, text in paragraphs)
        blocks.append([heading, "-" * len(heading), *content])
    body_texts = tuple(text for _, text in body)
    expected = Docstring(summary, body_texts, fields, texts, examples)
    return "\n".join(_stack(blocks)), expected


@pytest.mark.timeout(300)
@settings(deadline=None)
@given(case=_docstrings())
def test_generated_numpy_docstrings_parse_to_their_layout(
    case: tuple[str, Docstring],
) -> None:
    """Sections, field names and types, and prose paragraphs are all recovered.

    Each generated docstring is rendered from a known layout, so the parse
    must reproduce that layout exactly: the summary and body paragraphs, a
    field tuple for every field section present, prose kept apart from the
    fields around it, and the Examples block as literal text.
    """
    text, expected = case
    assert parse_docstring(text) == expected, text


_COMMIT = "a" * 40


def test_source_identity_reads_version_and_commit(tmp_path: PathType) -> None:
    """The happy path reads the version from TOML and the commit from git."""
    identity = builder.source_identity(
        tmp_path,
        read_pyproject=lambda _root: '[project]\nname = "pkg"\nversion = "1.2.3"\n',
        run_git=lambda _root: _COMMIT,
        run_git_status=lambda _root, _paths: "",
    )
    assert identity == {"version": "1.2.3", "commit": _COMMIT}


def test_source_identity_refuses_uncommitted_package_changes(
    tmp_path: PathType,
) -> None:
    """A dirty package would be read from the tree but credited to ``HEAD``."""
    watched: list[tuple[str, ...]] = []

    def run_git_status(_root: PathType, paths: cabc.Sequence[str]) -> str:
        """Report one modified and one untracked file in the package."""
        watched.append(tuple(paths))
        return " M cuprum/sh.py\n?? cuprum/extra.py\n"

    with pytest.raises(
        builder.SourceIdentityError,
        match=r"uncommitted changes .*cuprum/sh\.py, cuprum/extra\.py",
    ):
        builder.source_identity(
            tmp_path,
            read_pyproject=lambda _root: '[project]\nversion = "1.0"\n',
            run_git=lambda _root: _COMMIT,
            run_git_status=run_git_status,
        )
    assert watched == [builder.SOURCE_PATHS], "the package and metadata are checked"


def test_the_status_check_sees_untracked_files_git_config_would_hide(
    tmp_path: PathType,
) -> None:
    """An untracked module is found even with ``status.showUntrackedFiles=no``."""
    root = tmp_path / "checkout"
    (root / "cuprum").mkdir(parents=True)
    (root / "cuprum" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        '[project]\nversion = "1.0"\n', encoding="utf-8"
    )
    _git("init", "-q", str(root))
    _git("-C", str(root), "add", "-A")
    _git(
        "-C",
        str(root),
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit",
        "-q",
        "-m",
        "fixture",
    )
    _git("-C", str(root), "config", "status.showUntrackedFiles", "no")
    (root / "cuprum" / "added").mkdir()
    (root / "cuprum" / "added" / "module.py").write_text("", encoding="utf-8")
    with pytest.raises(builder.SourceIdentityError, match=r"cuprum/added/module\.py"):
        builder.source_identity(root)


def test_source_identity_wraps_a_failing_status(tmp_path: PathType) -> None:
    """A failing ``git status`` becomes a named error, not a raw one."""

    def run_git_status(_root: PathType, _paths: cabc.Sequence[str]) -> str:
        """Fail as ``git status`` does when it exits non-zero."""
        raise subprocess.CalledProcessError(128, ["git", "status"])

    with pytest.raises(builder.SourceIdentityError, match="uncommitted changes: "):
        builder.source_identity(
            tmp_path,
            read_pyproject=lambda _root: '[project]\nversion = "1.0"\n',
            run_git=lambda _root: _COMMIT,
            run_git_status=run_git_status,
        )


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        (None, r"cannot read module __init__\.py"),
        (b"\xff\xfe__all__ = []", r"cannot read module __init__\.py"),
        (b"__all__ = [", r"cannot parse module __init__\.py"),
    ],
    ids=["missing", "not-utf8", "syntax-error"],
)
def test_a_broken_package_init_is_refused(
    tmp_path: PathType, contents: bytes | None, message: str
) -> None:
    """The package ``__init__.py`` is read under the same error contract."""
    root = _write_package(tmp_path)
    init = root / "pkg" / "__init__.py"
    if contents is None:
        init.unlink()
    else:
        init.write_bytes(contents)
    with pytest.raises(ApiSourceError, match=message):
        load_api(root, "pkg")


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        (None, r"cannot read .*pages\.yaml"),
        (b"\xff\xfesites: {}", r"cannot read .*pages\.yaml"),
        (b"sites: [unclosed", r"cannot parse .*pages\.yaml"),
    ],
    ids=["missing", "not-utf8", "malformed-yaml"],
)
def test_a_broken_site_config_is_a_named_error(
    tmp_path: PathType, contents: bytes | None, message: str
) -> None:
    """The site configuration fails as ``PagesConfigError``, not a raw error."""
    pages = tmp_path / "pages.yaml"
    if contents is not None:
        pages.write_bytes(contents)
    with pytest.raises(builder.PagesConfigError, match=message):
        builder.documented_release(pages)


def test_source_identity_wraps_an_undecodable_pyproject(tmp_path: PathType) -> None:
    """A ``pyproject.toml`` that is not UTF-8 becomes a named error."""
    (tmp_path / "pyproject.toml").write_bytes(b"\xff\xfe[project]")
    with pytest.raises(builder.SourceIdentityError, match=r"cannot read pyproject"):
        builder.source_identity(tmp_path, run_git=lambda _root: _COMMIT)


def test_source_identity_wraps_an_unreadable_pyproject(tmp_path: PathType) -> None:
    """An ``OSError`` reading ``pyproject.toml`` becomes a named error."""

    def read_pyproject(_root: PathType) -> str:
        """Fail as an unreadable ``pyproject.toml`` does."""
        raise OSError("boom")

    with pytest.raises(
        builder.SourceIdentityError, match=r"cannot read pyproject\.toml"
    ):
        builder.source_identity(
            tmp_path, read_pyproject=read_pyproject, run_git=lambda _root: _COMMIT
        )


def test_source_identity_wraps_malformed_toml(tmp_path: PathType) -> None:
    """TOML that does not parse becomes a named error, not a raw exception."""
    with pytest.raises(
        builder.SourceIdentityError, match=r"cannot parse pyproject\.toml"
    ):
        builder.source_identity(
            tmp_path,
            read_pyproject=lambda _root: "not = valid = toml",
            run_git=lambda _root: _COMMIT,
        )


def test_source_identity_wraps_a_pyproject_without_version(
    tmp_path: PathType,
) -> None:
    """A ``pyproject.toml`` with no ``[project] version`` is refused."""
    with pytest.raises(
        builder.SourceIdentityError, match=r"names no \[project\] version"
    ):
        builder.source_identity(
            tmp_path,
            read_pyproject=lambda _root: '[project]\nname = "pkg"\n',
            run_git=lambda _root: _COMMIT,
        )


def test_source_identity_wraps_a_failing_git(tmp_path: PathType) -> None:
    """A non-zero git exit becomes a named error."""

    def run_git(_root: PathType) -> str:
        """Fail as ``git`` does when it exits non-zero."""
        raise subprocess.CalledProcessError(1, ["git"])

    with pytest.raises(builder.SourceIdentityError, match="cannot resolve the commit"):
        builder.source_identity(
            tmp_path,
            read_pyproject=lambda _root: '[project]\nversion = "1.0"\n',
            run_git=run_git,
        )


def test_source_identity_wraps_a_missing_git(tmp_path: PathType) -> None:
    """A missing ``git`` executable becomes a named error, not a raw one."""

    def run_git(_root: PathType) -> str:
        """Fail as when the ``git`` executable cannot be found."""
        raise FileNotFoundError("git")

    with pytest.raises(builder.SourceIdentityError, match="cannot resolve the commit"):
        builder.source_identity(
            tmp_path,
            read_pyproject=lambda _root: '[project]\nversion = "1.0"\n',
            run_git=run_git,
        )


def test_main_refuses_before_writing_when_identity_fails(
    tmp_path: PathType,
) -> None:
    """A checkout with no ``pyproject.toml`` stops the run before any output."""
    root = tmp_path / "missing"
    root.mkdir()
    output = tmp_path / "api.jinja"
    pages = _pages_config(tmp_path / "pages.yaml", "1.0")
    args = [
        "--cuprum-root",
        str(root),
        "--output",
        str(output),
        "--pages-config",
        str(pages),
    ]
    with pytest.raises(
        builder.SourceIdentityError, match=r"cannot read pyproject\.toml"
    ):
        builder.main(args)
    assert not output.exists()
