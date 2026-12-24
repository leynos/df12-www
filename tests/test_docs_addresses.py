"""Hold the published documentation to its addresses under ``/docs/``.

The hub and every bundle it lists are built from upstream repositories, and the
sub-sites link into them by hand. These tests read the built tree, so a bundle
that moves or a heading that is renamed upstream fails here rather than on the
published site.
"""

from __future__ import annotations

import re
import typing as typ
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from df12_pages.config import load_site_config

if typ.TYPE_CHECKING:
    import collections.abc as cabc

#: The first test here may have to build the whole site.
pytestmark = pytest.mark.timeout(600)

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = load_site_config(REPO_ROOT / "config" / "pages.yaml")

#: The flat addresses used before bundles moved beneath ``/docs/``.
_OLD_ADDRESS = re.compile(r"""href=["'](?:/|\.\./)*docs(?:-[^"'/]+)?\.html""")
_DOCS_LINK = re.compile(r"""href=["']/docs/([^"'#]*)#?([^"']*)["']""")


@pytest.fixture(scope="module")
def published(built_site: Path) -> Path:
    """Return the root of the freshly built site."""
    return built_site.parent


def _pages_outside_docs(root: Path) -> cabc.Iterator[tuple[Path, str]]:
    """Yield each page of the main site and sub-sites, without the bundles."""
    for path in sorted(root.rglob("*.html")):
        relative = path.relative_to(root)
        if relative.parts[0] == "docs" or relative.name.startswith("docs-"):
            continue
        yield relative, path.read_text(encoding="utf-8")


def test_the_hub_opens_a_page_of_every_bundle(published: Path) -> None:
    """Each configured bundle has one card, and its link names a real page."""
    hub = published / "docs" / "index.html"
    soup = BeautifulSoup(hub.read_text(encoding="utf-8"), "html.parser")
    targets = {
        (hub.parent / str(card["href"])).resolve()
        for card in soup.select("a.product-card__meta")
    }

    assert all(target.is_file() for target in targets), targets
    assert {target.parent for target in targets} == {
        (REPO_ROOT / page.document_dir).resolve() for page in SITE.pages.values()
    }


def test_section_pages_link_within_their_bundle(published: Path) -> None:
    """Each sidebar lists its bundle's own pages and leads back to the hub."""
    pages = sorted((published / "docs").glob("*/*.html"))
    assert pages, "the build should publish section pages"
    for page in pages:
        soup = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
        listed = {
            str(link["href"]).partition("#")[0]
            for link in soup.select(".doc-sidebar__groups a[href]")
        }
        bundle = page.parent.name
        assert f"/docs/{bundle}/{page.name}" in listed, page
        assert all(
            href.startswith(f"/docs/{bundle}/")
            and (published / href.lstrip("/")).is_file()
            for href in listed
        ), (page, listed)
        assert soup.select_one('.doc-sidebar__back[href="/docs/"]'), page


def test_links_into_the_documentation_land(published: Path) -> None:
    """Every link from the sites into ``/docs/`` finds its page and anchor."""
    broken = []
    found = 0
    for page, html in _pages_outside_docs(published):
        for path, fragment in _DOCS_LINK.findall(html):
            found += 1
            target = published / "docs" / path
            target = target / "index.html" if target.is_dir() else target
            if not target.is_file() or (
                fragment and f'id="{fragment}"' not in target.read_text("utf-8")
            ):
                broken.append(f"{page}: /docs/{path}#{fragment}")

    assert found, "the sub-sites should link into the documentation"
    assert not broken, broken


def test_no_page_links_to_an_old_address(published: Path) -> None:
    """Nothing on the site still points at the flat ``docs-*.html`` files."""
    stale = [
        str(page)
        for page, html in _pages_outside_docs(published)
        if _OLD_ADDRESS.search(html)
    ]
    assert not stale, stale
