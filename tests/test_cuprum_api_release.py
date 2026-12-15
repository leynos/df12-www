"""The Cuprum release the API reference is generated from.

``scripts/build_cuprum_api_data.py`` refuses a Cuprum checkout whose version is
not the release ``config/pages.yaml`` documents. The checkout spells a
pre-release as ``0.2.0-beta1`` and PyPI as ``0.2.0b1``, so the two are compared
under PEP 440 rather than as text.
"""

from __future__ import annotations

import typing as typ

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts import build_cuprum_api_data as builder

if typ.TYPE_CHECKING:
    from pathlib import Path as PathType

_COMMIT = "a" * 40


def test_a_hyphenated_pre_release_matches_its_normalized_spelling() -> None:
    """``0.2.0-beta1`` in ``pyproject.toml`` is PyPI's ``0.2.0b1``."""
    builder.check_release({"version": "0.2.0-beta1", "commit": _COMMIT}, "0.2.0b1")


def test_a_different_release_is_refused_naming_both_versions() -> None:
    """The error says which release the checkout is and which the site wants."""
    with pytest.raises(builder.ReleaseMismatchError) as excinfo:
        builder.check_release({"version": "0.2.0-beta1", "commit": _COMMIT}, "0.2.0b2")
    message = str(excinfo.value)
    assert "0.2.0-beta1" in message
    assert "but the site documents 0.2.0b2" in message


def test_an_invalid_release_cannot_be_compared() -> None:
    """A version PEP 440 cannot read is refused rather than compared as text."""
    with pytest.raises(
        builder.ReleaseMismatchError, match="cannot compare Cuprum versions"
    ):
        builder.check_release({"version": "0.2.0-beta1", "commit": _COMMIT}, "banana")


def test_the_documented_release_is_read_from_the_site_config(
    tmp_path: PathType,
) -> None:
    """``cuprum_pypi`` under the Cuprum sub-site's template variables is used."""
    pages = tmp_path / "pages.yaml"
    pages.write_text(
        'sites:\n  cuprum:\n    template_vars:\n      cuprum_pypi: "0.2.0b1"\n',
        encoding="utf-8",
    )
    assert builder.documented_release(pages) == "0.2.0b1"


def test_a_site_config_without_a_release_is_refused(tmp_path: PathType) -> None:
    """A config that names no Cuprum release stops the build."""
    pages = tmp_path / "pages.yaml"
    pages.write_text("sites:\n  cuprum:\n    template_vars: {}\n", encoding="utf-8")
    with pytest.raises(
        builder.ReleaseMismatchError,
        match=r"names no sites\.cuprum\.template_vars\.cuprum_pypi",
    ):
        builder.documented_release(pages)


_RELEASES = st.tuples(
    st.integers(min_value=0, max_value=30),
    st.integers(min_value=0, max_value=30),
    st.integers(min_value=0, max_value=30),
    st.integers(min_value=0, max_value=9),
)


@settings(deadline=None)
@given(checkout=_RELEASES, documented=_RELEASES)
def test_release_spellings_compare_by_number(
    checkout: tuple[int, int, int, int], documented: tuple[int, int, int, int]
) -> None:
    """``X.Y.Z-betaN`` matches ``X.Y.ZbN`` exactly when the numbers agree."""
    major, minor, patch, beta = checkout
    identity = {"version": f"{major}.{minor}.{patch}-beta{beta}", "commit": _COMMIT}
    major, minor, patch, beta = documented
    release = f"{major}.{minor}.{patch}b{beta}"
    if checkout == documented:
        builder.check_release(identity, release)
    else:
        with pytest.raises(builder.ReleaseMismatchError, match="but the site"):
            builder.check_release(identity, release)
