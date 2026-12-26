"""Hold the published documentation to its addresses under ``/docs/``.

The hub and every bundle it lists are built from upstream repositories, and the
sub-sites link into them by hand. These tests read the built tree, so a bundle
that moves or a heading that is renamed upstream fails here rather than on the
published site.
"""

from __future__ import annotations

import collections
import re
import typing as typ
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from df12_pages.config import load_site_config
from df12_pages.doc_addresses import bundle_dir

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
        bundle_dir(REPO_ROOT / page.output_dir, page.output_slug).resolve()
        for page in SITE.pages.values()
    }


@pytest.fixture(scope="module")
def sections(published: Path) -> dict[str, BeautifulSoup]:
    """Parse every published section page, keyed by its address."""
    return {
        f"/{path.relative_to(published).as_posix()}": BeautifulSoup(
            path.read_text(encoding="utf-8"), "html.parser"
        )
        for path in sorted((published / "docs").glob("*/*.html"))
    }


def _sidebar_links(soup: BeautifulSoup) -> set[str]:
    """Return the addresses a section page's sidebar lists."""
    return {str(a["href"]) for a in soup.select(".doc-sidebar__groups a[href]")}


def test_each_sidebar_leads_to_its_own_page_and_the_hub(
    sections: dict[str, BeautifulSoup],
) -> None:
    """A section page lists itself and has a way back to ``/docs/``."""
    assert sections, "the build should publish section pages"
    unlisted = [
        url for url, soup in sections.items() if url not in _sidebar_links(soup)
    ]
    stranded = [
        url
        for url, soup in sections.items()
        if not soup.select_one('.doc-sidebar__back[href="/docs/"]')
    ]
    assert not unlisted, unlisted
    assert not stranded, stranded


def test_sidebar_links_land_within_their_bundle(
    sections: dict[str, BeautifulSoup],
) -> None:
    """Every sidebar link finds a page and anchor of the bundle it is in."""
    bundles: dict[str, set[str]] = {}
    for url, soup in sections.items():
        anchors = {f"{url}#{tag['id']}" for tag in soup.select("[id]")}
        bundles.setdefault(url.rpartition("/")[0], set()).update({url}, anchors)

    links = {
        (url, link) for url, soup in sections.items() for link in _sidebar_links(soup)
    }
    broken = [
        (url, link)
        for url, link in links
        if link not in bundles[url.rpartition("/")[0]]
    ]
    assert any("#" in link for _, link in links), (
        "some sidebar should list a subsection"
    )
    assert not broken, broken


def _docs_link_lands(root: Path, path: str, fragment: str) -> bool:
    """Return whether ``/docs/<path>#<fragment>`` names a page and an anchor."""
    target = root / "docs" / path
    if target.is_dir():
        target /= "index.html"
    if not target.is_file():
        return False
    if not fragment:
        return True
    return f'id="{fragment}"' in target.read_text(encoding="utf-8")


def test_links_into_the_documentation_land(published: Path) -> None:
    """Every link from the sites into ``/docs/`` finds its page and anchor."""
    links = {
        (page, path, fragment)
        for page, html in _pages_outside_docs(published)
        for path, fragment in _DOCS_LINK.findall(html)
    }
    broken = [
        f"{page}: /docs/{path}#{fragment}"
        for page, path, fragment in links
        if not _docs_link_lands(published, path, fragment)
    ]

    assert links, "the sub-sites should link into the documentation"
    assert not broken, broken


def test_links_between_sections_land(
    published: Path, sections: dict[str, BeautifulSoup]
) -> None:
    """A guide's links to its own headings find the page and anchor."""
    links = {
        (url, path, fragment)
        for url, soup in sections.items()
        for path, fragment in _DOCS_LINK.findall(str(soup.select(".doc-prose")))
    }
    broken = [
        f"{url}: /docs/{path}#{fragment}"
        for url, path, fragment in links
        if not _docs_link_lands(published, path, fragment)
    ]

    assert any(fragment for _, _, fragment in links), (
        "some guide should link to one of its subsections"
    )
    assert not broken, broken


def test_no_section_page_repeats_an_id(sections: dict[str, BeautifulSoup]) -> None:
    """Each link's anchor names one element, leaving aside a diagram's own ids."""
    repeated = {}
    for url, soup in sections.items():
        ids = collections.Counter(
            str(element["id"])
            for element in soup.select("[id]")
            if element.find_parent("svg") is None
        )
        if extra := [name for name, count in ids.items() if count > 1]:
            repeated[url] = extra

    assert not repeated, repeated


def test_no_page_links_to_an_old_address(published: Path) -> None:
    """Nothing, the documentation included, links to a flat ``docs-*.html``.

    The build never prunes ``public/``, so files a local tree still holds from
    before the move are skipped rather than read as published pages.
    """
    stale = [
        str(path.relative_to(published))
        for path in sorted(published.rglob("*.html"))
        if not (path.parent == published and path.name.startswith("docs"))
        and _OLD_ADDRESS.search(path.read_text(encoding="utf-8"))
    ]
    assert not stale, stale
