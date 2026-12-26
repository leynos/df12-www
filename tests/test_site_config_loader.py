"""Regression tests for configuration loader path handling."""

from __future__ import annotations

import posixpath
import string
import typing as typ
from urllib.parse import quote

import pytest
from hypothesis import given
from hypothesis import strategies as st

from df12_pages.config import SiteConfigError, load_site_config
from df12_pages.config.loader import _resolve_output_slug

if typ.TYPE_CHECKING:
    from pathlib import Path


def test_shared_content_sources_resolve_relative_to_config_file(tmp_path: Path) -> None:
    """Relative shared-content sources should anchor to the YAML file location."""
    config_dir = tmp_path / "config"
    shared_dir = config_dir / "shared"
    shared_dir.mkdir(parents=True)
    source = shared_dir / "privacy.md"
    source.write_text("# Privacy Policy\n", encoding="utf-8")

    pages_yaml = config_dir / "pages.yaml"
    pages_yaml.write_text(
        """
defaults:
  docs_index_output: public/docs/index.html
pages:
  getting-started:
    title: Getting started
    output: public/getting-started.html
    source_url: https://example.com/guide.md
shared_content:
  privacy-policy:
    label: Privacy Policy
    source: shared/privacy.md
    output_slug: privacy-policy
""".lstrip(),
        encoding="utf-8",
    )

    config = load_site_config(pages_yaml)

    assert config.shared_content["privacy-policy"].source == str(source)


_SITE_YAML_PREFIX = """\
defaults:
  docs_index_output: public/docs/index.html
pages:
  getting-started:
    source_url: https://example.com/guide.md
sites:
  demo:
    output_dir: public/demo
    templates_dir: templates/demo
    stylesheet: assets/demo.css
"""


def test_content_pages_parsed(tmp_path: Path) -> None:
    """YAML with content_pages list produces populated SubSiteConfig."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        _SITE_YAML_PREFIX
        + """\
    content_pages:
      - key: arch
        template: pages/arch.jinja
        label: Architecture
        output_slug: architecture
      - key: proto
        template: pages/proto.jinja
""",
        encoding="utf-8",
    )
    config = load_site_config(pages_yaml)
    cp = config.sites["demo"].content_pages
    assert len(cp) == 2  # noqa: PLR2004
    assert cp[0].key == "arch"
    assert cp[0].label == "Architecture"
    assert cp[0].template == "pages/arch.jinja"
    assert cp[0].output_slug == "architecture"
    # Defaults
    assert cp[1].label == "Proto"
    assert cp[1].output_slug == "proto"


def test_content_pages_missing_key_raises(tmp_path: Path) -> None:
    """Entry without 'key' raises SiteConfigError."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        _SITE_YAML_PREFIX
        + """\
    content_pages:
      - template: pages/demo.jinja
""",
        encoding="utf-8",
    )
    with pytest.raises(SiteConfigError, match="requires"):
        load_site_config(pages_yaml)


def test_content_pages_missing_template_raises(tmp_path: Path) -> None:
    """Entry without 'template' raises SiteConfigError."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        _SITE_YAML_PREFIX
        + """\
    content_pages:
      - key: demo
""",
        encoding="utf-8",
    )
    with pytest.raises(SiteConfigError, match="requires"):
        load_site_config(pages_yaml)


def test_content_pages_defaults(tmp_path: Path) -> None:
    """Missing label defaults to titlecased key; missing output_slug defaults to key."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        _SITE_YAML_PREFIX
        + """\
    content_pages:
      - key: database-backends
        template: pages/db.jinja
""",
        encoding="utf-8",
    )
    config = load_site_config(pages_yaml)
    cp = config.sites["demo"].content_pages[0]
    assert cp.label == "Database Backends"
    assert cp.output_slug == "database-backends"


def test_page_category_defaults_to_tool(tmp_path: Path) -> None:
    """Pages without an explicit category fall back to the 'tool' default."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        """\
defaults:
  docs_index_output: public/docs/index.html
pages:
  getting-started:
    source_url: https://example.com/guide.md
""",
        encoding="utf-8",
    )
    config = load_site_config(pages_yaml)
    assert config.pages["getting-started"].category == "tool"


def test_page_category_parsed_and_default_overridable(tmp_path: Path) -> None:
    """Explicit page categories win over the defaults-level category."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        """\
defaults:
  docs_index_output: public/docs/index.html
  category: library
pages:
  getting-started:
    source_url: https://example.com/guide.md
  helper:
    source_url: https://example.com/helper.md
    category: skill
""",
        encoding="utf-8",
    )
    config = load_site_config(pages_yaml)
    assert config.pages["getting-started"].category == "library"
    assert config.pages["helper"].category == "skill"


def test_page_category_invalid_raises(tmp_path: Path) -> None:
    """An unknown category value fails loading with a clear error."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        """\
defaults:
  docs_index_output: public/docs/index.html
pages:
  getting-started:
    source_url: https://example.com/guide.md
    category: gadget
""",
        encoding="utf-8",
    )
    with pytest.raises(SiteConfigError, match="unknown category 'gadget'"):
        load_site_config(pages_yaml)


def test_documentation_bundles_live_under_a_docs_directory(tmp_path: Path) -> None:
    """A bundle's path is ``docs/<key>`` unless its entry names another slug."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        """\
pages:
  netsuke:
    source_url: https://example.com/guide.md
  pg-embedded-setup-unpriv:
    source_url: https://example.com/guide.md
    output_slug: docs/pg-embedded
""",
        encoding="utf-8",
    )

    config = load_site_config(pages_yaml)

    netsuke = config.pages["netsuke"]
    renamed = config.pages["pg-embedded-setup-unpriv"]
    assert netsuke.output_slug == "docs/netsuke"
    assert renamed.output_slug == "docs/pg-embedded"
    assert config.docs_index_output.as_posix() == "public/docs/index.html"


@pytest.mark.parametrize("slug", ["", "/", "//"])
def test_an_empty_output_slug_is_refused(tmp_path: Path, slug: str) -> None:
    """An empty slug would give ``//section.html``, which leaves the site."""
    pages_yaml = tmp_path / "pages.yaml"
    pages_yaml.write_text(
        f"""\
pages:
  netsuke:
    source_url: https://example.com/guide.md
    output_slug: "{slug}"
""",
        encoding="utf-8",
    )

    with pytest.raises(SiteConfigError, match="'netsuke' has an empty 'output_slug'"):
        load_site_config(pages_yaml)


@pytest.mark.parametrize(
    "slug",
    [
        "../outside",
        "docs/../../outside",
        "docs/.",
        "docs//netsuke",
        "docs/c#sharp",
        "docs/what?",
        "docs/50%25",
        "docs/two words",
        "docs\\netsuke",
        "docs/netsuke\n",
    ],
)
def test_a_slug_that_is_not_a_plain_path_is_refused(slug: str) -> None:
    """A slug must name one place, whether read as a directory or a URL."""
    with pytest.raises(SiteConfigError, match="'key' has an invalid 'output_slug'"):
        _resolve_output_slug("key", {"output_slug": slug})


def test_a_key_that_is_not_a_plain_path_is_refused() -> None:
    """The default slug is held to the same rule as an explicit one."""
    with pytest.raises(SiteConfigError, match="invalid 'output_slug'"):
        _resolve_output_slug("c#", {})


@pytest.mark.parametrize("slug", ["docs/v0.2", "docs/..hidden", "a_b/~c"])
def test_a_dot_within_a_segment_is_kept(slug: str) -> None:
    """Only a segment that is itself ``.`` or ``..`` changes the path."""
    assert _resolve_output_slug("key", {"output_slug": slug}) == slug


_SEGMENTS = st.text(string.ascii_lowercase + string.digits + "-", min_size=1)
_OUTER_SLASHES = st.text("/", max_size=2)


@given(
    segments=st.lists(_SEGMENTS, min_size=1, max_size=4),
    before=_OUTER_SLASHES,
    after=_OUTER_SLASHES,
)
def test_an_output_slug_only_loses_its_outer_slashes(
    segments: list[str], before: str, after: str
) -> None:
    """However a path is delimited, it resolves to the same inner path."""
    path = "/".join(segments)

    resolved = _resolve_output_slug("key", {"output_slug": f"{before}{path}{after}"})

    assert resolved == path


_PATH_PARTS = st.one_of(
    st.sampled_from([".", "..", "/", "docs"]),
    st.text(string.ascii_letters + string.digits + "-_.~/#?%\\ \né", max_size=6),
)


def _names_one_place(slug: str) -> bool:
    """Return whether a slug is unchanged by URL quoting and path normalization."""
    return (
        slug != ""
        and quote(slug) == slug
        and posixpath.normpath(slug) == slug
        and slug.split("/", maxsplit=1)[0] not in {".", ".."}
    )


@given(raw=st.lists(_PATH_PARTS, max_size=6).map("".join))
def test_a_slug_is_accepted_only_if_it_names_one_place(raw: str) -> None:
    """The loader's rule agrees with the URL and path libraries on any input."""
    slug = raw.strip("/")

    if _names_one_place(slug):
        assert _resolve_output_slug("key", {"output_slug": raw}) == slug
    else:
        with pytest.raises(SiteConfigError, match="'output_slug'"):
            _resolve_output_slug("key", {"output_slug": raw})


@given(key=_SEGMENTS)
def test_a_bundle_without_a_slug_uses_its_key(key: str) -> None:
    """The default path is always the key beneath ``docs/``."""
    assert _resolve_output_slug(key, {}) == f"docs/{key}"
