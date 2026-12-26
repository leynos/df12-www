"""Tests for the directory and URL derived from a bundle's output slug."""

from __future__ import annotations

import string
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from hypothesis import given
from hypothesis import strategies as st

from df12_pages.doc_addresses import bundle_dir, section_url

_SEGMENTS = st.text(
    string.ascii_letters + string.digits + "-_.~", min_size=1, max_size=8
).filter(lambda segment: segment not in {".", ".."})
_SLUGS = st.lists(_SEGMENTS, min_size=1, max_size=4).map("/".join)


def test_a_bundle_is_a_directory_beneath_the_output_root() -> None:
    """The slug's segments become directories."""
    assert bundle_dir(Path("public"), "docs/netsuke") == Path("public/docs/netsuke")


def test_a_section_url_starts_at_the_site_root() -> None:
    """A section links the same way from every page of the site."""
    assert (
        section_url("docs/netsuke", "introduction") == "/docs/netsuke/introduction.html"
    )


@given(slug=_SLUGS)
def test_a_section_is_served_from_where_it_is_written(slug: str) -> None:
    """A browser following the URL asks for the file the generator wrote."""
    root = Path("public")
    written = bundle_dir(root, slug) / "introduction.html"

    requested = urlsplit(
        urljoin("https://example.com/", section_url(slug, "introduction"))
    )

    assert requested.netloc == "example.com"
    assert requested.path == f"/{written.relative_to(root).as_posix()}"
