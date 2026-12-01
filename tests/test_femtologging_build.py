"""Published femtologging routes, assets, and runnable sample contracts."""

from __future__ import annotations

import os
import subprocess
import typing as typ
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from bs4 import BeautifulSoup

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

# The first test also runs the shared full-site build fixture.
pytestmark = pytest.mark.timeout(300)

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
SITE = PUBLIC / "femtologging"
EXPECTED_PAGE_COUNT = 28
SAMPLES = ROOT / "templates/femtologging/samples"
RELEASE_SOURCE = "https://github.com/leynos/femtologging/blob/v0.2.0-beta1/"
SAMPLE_PAGES = (
    ("first-record.py", "getting-started"),
    ("console-and-file.py", "examples"),
    ("request-context.py", "examples"),
    ("stdlib-handler.py", "examples"),
)
CONTEXT_COLLISION_RUNNER = """\
import runpy
import sys
from femtologging import log_context

with log_context(request_id="outer value"):
    runpy.run_path(sys.argv[1], run_name="__main__")
"""


def _rendered_sample_output(filename: str, slug: str) -> str:
    """Read the displayed transcript following the matching sample."""
    soup = BeautifulSoup((SITE / slug / "index.html").read_text(), "html.parser")
    panel = soup.select_one(f'.fl-code:has(a[download][href$="/{filename}"])')
    assert panel is not None, filename
    output = panel.find_next_sibling(class_="fl-output")
    assert output is not None, filename
    transcript = output.select_one("samp")
    assert transcript is not None, filename
    return transcript.get_text(strip=True) + "\n"


@pytest.fixture(scope="module")
def femtologging_sample_python() -> Path:
    """Use a separate interpreter with the exact published wheel installed."""
    executable = os.environ.get("FEMTOLOGGING_SAMPLE_PYTHON")
    if not executable:
        pytest.skip(
            "set FEMTOLOGGING_SAMPLE_PYTHON to a Python with femtologging 0.2.0b1"
        )
    python = Path(executable).absolute()
    assert python.is_file(), python
    version = subprocess.run(  # noqa: S603 - contributor selects the interpreter explicitly
        [
            python,
            "-I",
            "-c",
            "from importlib.metadata import version; print(version('femtologging'))",
        ],
        capture_output=True,
        check=True,
        text=True,
        timeout=10,
    )
    assert version.stdout.strip() == "0.2.0b1", python
    return python


def test_routes_and_local_destinations_exist(built_site: Path) -> None:
    """Every published journey and local fragment resolves after a native build."""
    assert built_site.is_dir()
    pages = sorted(SITE.rglob("index.html"))
    assert len(pages) == EXPECTED_PAGE_COUNT
    for page in pages:
        soup = BeautifulSoup(page.read_text(), "html.parser")
        assert len(soup.select("h1")) == 1, page
        assert soup.select_one(
            'link[href="/femtologging/assets/styles/femtologging.css"]'
        )
        ids = [tag["id"] for tag in soup.select("[id]")]
        assert len(ids) == len(set(ids)), page
        for tag in soup.select("[href], [src]"):
            url = urlsplit(str(tag.get("href") or tag.get("src")))
            if url.scheme or url.netloc:
                continue
            target = PUBLIC / unquote(url.path).lstrip("/") if url.path else page
            if target.is_dir():
                target /= "index.html"
            assert target.is_file(), (page, tag, target)
            if url.fragment and target.suffix == ".html":
                destination = BeautifulSoup(target.read_text(), "html.parser")
                assert destination.find(id=unquote(url.fragment)), (page, tag)


def test_code_panels_match_downloadable_programs(built_site: Path) -> None:
    """Highlighted code and downloads preserve the same complete source program."""
    assert built_site.is_dir()
    seen = set()
    for page in SITE.rglob("index.html"):
        soup = BeautifulSoup(page.read_text(), "html.parser")
        for panel in soup.select(".fl-code"):
            link = panel.select_one("a[download]")
            if link is None:
                continue
            filename = Path(str(link["href"])).name
            source = (SAMPLES / filename).read_text()
            rendered = panel.select_one(".fl-syntax code")
            assert rendered is not None, page
            assert rendered.get_text().rstrip() == source.rstrip(), (page, filename)
            assert (PUBLIC / str(link["href"]).lstrip("/")).read_text() == source
            region = panel.select_one('.fl-code__scroll[tabindex="0"][aria-label]')
            assert region is not None, page
            seen.add(filename)
    assert seen == {path.name for path in SAMPLES.glob("*.py")}


@pytest.mark.parametrize(
    "sample",
    [
        *(pytest.param((name, slug, ()), id=name) for name, slug in SAMPLE_PAGES),
        pytest.param(
            ("request-context.py", "examples", ("-c", CONTEXT_COLLISION_RUNNER)),
            id="request-context-overrides-outer-field",
        ),
    ],
)
def test_published_sample_produces_its_displayed_output(
    femtologging_sample_python: Path,
    built_site: Path,
    sample: tuple[str, str, tuple[str, ...]],
) -> None:
    """Run each complete program against the release outside the site environment."""
    assert built_site.is_dir()
    filename, slug, runner = sample
    result = subprocess.run(  # noqa: S603 - the fixture supplies the checked interpreter
        [femtologging_sample_python, "-I", *runner, SAMPLES / filename],
        capture_output=True,
        check=False,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == "", filename
    assert result.stdout == _rendered_sample_output(filename, slug)


def test_request_context_transcript_matches_snapshot(
    built_site: Path, snapshot: SnapshotAssertion
) -> None:
    """Pin the deterministic structured fields and message displayed on the site."""
    assert built_site.is_dir()
    output = _rendered_sample_output("request-context.py", "examples")
    assert output.removesuffix("\n") == snapshot


@pytest.mark.parametrize(
    ("group", "symbol"),
    [("loggers", "get_logger"), ("records-and-filters", "log_context")],
)
def test_api_signature_and_source_match_release(
    built_site: Path, group: str, symbol: str, snapshot: SnapshotAssertion
) -> None:
    """Pin representative wheel and stub signatures and their tagged source links."""
    assert built_site.is_dir()
    page = SITE / "docs" / "api" / group / "index.html"
    soup = BeautifulSoup(page.read_text(), "html.parser")
    section = soup.select_one(f'section.fl-symbol[aria-labelledby="{symbol}"]')
    assert section is not None, symbol
    signature = section.select_one("pre code")
    assert signature is not None, symbol
    declaration = section.select_one(".fl-contract a[href]")
    assert declaration is not None, symbol
    assert str(declaration["href"]).startswith(f"{RELEASE_SOURCE}femtologging/")
    assert " ".join(signature.get_text().split()) == snapshot


def test_release_status_and_legal_art_boundaries(built_site: Path) -> None:
    """Every page names the published pre-release; policies exclude survey fiction."""
    assert built_site.is_dir()
    for page in SITE.rglob("index.html"):
        soup = BeautifulSoup(page.read_text(), "html.parser")
        text = soup.get_text().lower()
        assert "0.2.0-beta1" in text, page
        assert "pre-release" in text, page
        for stale in ("forthcoming", "prospective", "documented source"):
            assert stale not in text, (page, stale)
        for figure in soup.select("figure"):
            caption = figure.find("figcaption")
            assert caption is not None, page
            assert caption.get_text(strip=True), page
    design = BeautifulSoup((SITE / "design" / "index.html").read_text(), "html.parser")
    assert "fictional scientific illustration" in design.get_text().lower()
    for slug in ("privacy-policy", "terms-of-use", "code-of-conduct"):
        soup = BeautifulSoup((SITE / slug / "index.html").read_text(), "html.parser")
        assert soup.select_one(".fl-legal")
        assert not soup.select("figure, .fl-specimens"), slug


def test_chrome_offers_df12_and_legal_pages_follow_the_shared_layout(
    built_site: Path,
) -> None:
    """Every page links back to df12; legal pages use the breadcrumb panel."""
    assert built_site.is_dir()
    for page in SITE.rglob("index.html"):
        soup = BeautifulSoup(page.read_text(), "html.parser")
        for nav in ("Primary", "Mobile primary"):
            up = soup.select_one(f'nav[aria-label="{nav}"] .fl-nav__up a[href="/"]')
            assert up is not None, (page, nav)
            assert "df12" in up.get_text(), (page, nav)
    for slug in ("privacy-policy", "terms-of-use", "code-of-conduct"):
        soup = BeautifulSoup((SITE / slug / "index.html").read_text(), "html.parser")
        crumbs = soup.select('nav.fl-crumbs[aria-label="Breadcrumb"] li')
        assert crumbs[-1].get("aria-current") == "page", slug
        panel = soup.select_one(".fl-legal-page__panel")
        assert panel is not None, slug
        assert panel.select_one(".fl-legal-page__eyebrow"), slug
        assert panel.select_one("h1"), slug
        assert panel.select_one("article.fl-legal"), slug
        assert not soup.select(".fl-page-head"), slug
