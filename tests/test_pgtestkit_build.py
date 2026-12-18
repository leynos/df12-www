"""Invariants the published pgtestkit sub-site must hold.

The page says its examples run, so every panel that names a file has to be
that file, from the workspace ``make pgtestkit-samples`` compiles and runs,
and the release the page names has to be the one the workspace pins. The rest
are promises a template edit could quietly break: that links into the users'
guide land, that each choice has its example, that colour stays out of the
markup, and that legal pages carry no art.

The ``built_site`` fixture in ``conftest.py`` runs the full ``bun run
build``. Running the samples needs a Rust toolchain, ``pg_worker``, and the
network, so it is a make target rather than a test here.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from bs4 import BeautifulSoup

from df12_pages.config import load_site_config

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLIC = REPO_ROOT / "public"
PUBLIC_SITE = PUBLIC / "pgtestkit"
TEMPLATES = REPO_ROOT / "templates" / "pgtestkit"
SAMPLES = TEMPLATES / "samples"
CONFIG = REPO_ROOT / "config" / "pages.yaml"
STYLESHEET_HREF = "/pgtestkit/assets/styles/pgtestkit.css"
LEGAL_PAGES = ("privacy-policy", "terms-of-use", "code-of-conduct")
PAGES = ("", *LEGAL_PAGES)

#: daisyUI component names. daisyUI emits every component into the utilities
#: layer, so any of these as a class token would restyle the element and beat
#: the sub-site's components-layer rules; the partials use `pk-` names.
DAISY_COMPONENT_TOKENS = frozenset(
    {"btn", "badge", "card", "status", "steps", "step", "hero", "menu", "footer"}
)

pytestmark = pytest.mark.timeout(300)


def _site():  # noqa: ANN202 - the config model is internal to df12_pages
    """Return the pgtestkit sub-site's configuration."""
    return load_site_config(CONFIG).sites["pgtestkit"]


def _soup(page: str) -> BeautifulSoup:
    """Parse one published page, named by its path under the sub-site."""
    html = (PUBLIC_SITE / page / "index.html").read_text(encoding="utf-8")
    return BeautifulSoup(html, "html.parser")


@pytest.mark.parametrize("page", PAGES)
def test_every_page_has_the_site_chrome(built_site: Path, page: str) -> None:
    """Each page has one h1, the primary navigation, and the compiled sheet."""
    assert built_site.is_dir()
    soup = _soup(page)
    assert len(soup.select("h1")) == 1
    assert soup.select_one("header.pk-mast nav[aria-label='Primary']")
    assert soup.select_one("main#main-content")
    hrefs = [link.get("href") for link in soup.select("link[rel=stylesheet]")]
    assert hrefs == [STYLESHEET_HREF]


def _local_reference_resolves(raw: str, page: str) -> bool:
    """Return True when a local href or src resolves to a file and fragment."""
    url = urlsplit(raw)
    if url.scheme or url.netloc:
        return True
    path = url.path or f"/pgtestkit/{page}/"
    target = PUBLIC / unquote(path).lstrip("/")
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file():
        return False
    if not url.fragment:
        return True
    html = BeautifulSoup(target.read_text(encoding="utf-8"), "html.parser")
    return html.find(id=url.fragment) is not None


@pytest.mark.parametrize("page", PAGES)
def test_local_links_and_fragments_resolve(built_site: Path, page: str) -> None:
    """Every local href and src is published, and every fragment names an id.

    The users' guide is generated from upstream headings, so a renamed heading
    would otherwise leave a link here pointing at the top of a page, or at
    nothing.
    """
    assert built_site.is_dir()
    refs = (
        str(tag.get("href") or tag.get("src"))
        for tag in _soup(page).select("[href], [src]")
    )
    broken = [raw for raw in refs if not _local_reference_resolves(raw, page)]
    assert not broken, f"/pgtestkit/{page} links to nothing at: {broken}"


def test_responsive_images_are_published(built_site: Path) -> None:
    """Every candidate in every srcset exists, not only the fallback src."""
    assert built_site.is_dir()
    candidates = [
        candidate.split()[0]
        for tag in _soup("").select("[srcset]")
        for candidate in str(tag["srcset"]).split(",")
    ]
    assert candidates, "the home page should offer responsive images"
    missing = [c for c in candidates if not (PUBLIC / c.lstrip("/")).is_file()]
    assert not missing


def test_sample_panels_are_the_files_they_name(built_site: Path) -> None:
    """Each sample panel shows its file verbatim; the manifest, from its table on.

    Every test in the workspace is shown, so none can go stale unnoticed.
    """
    assert built_site.is_dir()
    shown = set()
    for panel in _soup("").select("[data-pk-sample]"):
        name = str(panel["data-pk-sample"])
        pre = panel.select_one("pre")
        assert pre is not None, f"{name}: the panel has no code"
        source = (SAMPLES / name).read_text(encoding="utf-8")
        if name.endswith("Cargo.toml"):
            source = source[source.index("[dev-dependencies]") :]
        assert pre.get_text().strip() == source.strip(), f"{name} differs"
        shown.add(name)
    tests = {str(p.relative_to(SAMPLES)) for p in SAMPLES.glob("*/tests/*.rs")}
    assert shown == tests | {"first-test/Cargo.toml"}


def test_the_documented_release_is_the_one_the_samples_run_on() -> None:
    """The config, both manifests, the lock, and the guide agree on the release."""
    config = load_site_config(CONFIG)
    variables = _site().template_vars
    version = variables["pgtestkit_version"]
    locked = tomllib.loads((SAMPLES / "Cargo.lock").read_text(encoding="utf-8"))
    assert [p["version"] for p in locked["package"] if p["name"] == "pgtestkit"] == [
        version
    ]
    for crate in ("first-test", "examples"):
        manifest = tomllib.loads(
            (SAMPLES / crate / "Cargo.toml").read_text(encoding="utf-8")
        )
        requirement = manifest["dev-dependencies"]["pgtestkit"]
        if isinstance(requirement, dict):
            requirement = requirement["version"]
        assert requirement == version, crate
        assert manifest["dev-dependencies"]["rstest"] == variables["rstest_version"]
        assert manifest["package"]["rust-version"] == variables["rust_floor"]
    assert f"/v{version}" in variables["source_base"]
    assert f"/{version}/" in variables["api_url"]
    guide = config.pages["pg-embedded-setup-unpriv"]
    assert guide.latest_release == f"v{version}"


def test_each_choice_shows_the_example_in_its_place(built_site: Path) -> None:
    """Choices and examples match in number and order, and the CSS covers them.

    The stylesheet pairs the nth choice with the nth example, so a sixth
    example would be unreachable without a sixth selector.
    """
    assert built_site.is_dir()
    soup = _soup("")
    choices = [str(i["value"]) for i in soup.select("input[name=example]")]
    sheets = [str(a["data-pk-example"]) for a in soup.select("[data-pk-example]")]
    assert choices == sheets
    css = (REPO_ROOT / "src/styles/pgtestkit/home.css").read_text(encoding="utf-8")
    covered = re.findall(
        r"\.pk-choice:nth-of-type\((\d)\) :checked\) \.pk-example:nth-child\((\d)\)",
        css,
    )
    expected = [(str(n), str(n)) for n in range(1, len(choices) + 1)]
    assert covered == expected
    for link in soup.select("[data-pk-choose]"):
        assert link["data-pk-choose"] in choices


def test_templates_carry_no_colour_literals() -> None:
    """Colour lives in the theme: no hex, and no arbitrary colour utility."""
    for template in TEMPLATES.rglob("*.jinja"):
        source = template.read_text(encoding="utf-8")
        # The theme-color meta tag cannot read a custom property.
        source = re.sub(r'<meta name="theme-color"[^>]*>', "", source)
        assert not re.search(r"#[0-9a-fA-F]{6}\b|-\[#|rgba?\(", source), template


@pytest.mark.parametrize("page", PAGES)
def test_no_class_collides_with_a_daisyui_component(
    built_site: Path, page: str
) -> None:
    """The markup uses `pk-` names where daisyUI has a component."""
    assert built_site.is_dir()
    tokens = {token for tag in _soup(page).select("[class]") for token in tag["class"]}
    assert not tokens & DAISY_COMPONENT_TOKENS


def test_code_scrollers_have_a_named_tab_stop(built_site: Path) -> None:
    """Scrolled-away code is reachable from the keyboard, under its own name."""
    assert built_site.is_dir()
    scrollers = _soup("").select(".pk-code__scroll")
    assert scrollers
    labels = [str(s.get("aria-label")) for s in scrollers]
    assert all(s.get("tabindex") == "0" for s in scrollers)
    assert len(set(labels)) == len(labels), f"repeated region names: {labels}"


@pytest.mark.parametrize("page", LEGAL_PAGES)
def test_legal_pages_carry_no_art(built_site: Path, page: str) -> None:
    """No photograph or drawing appears on a legal page."""
    assert built_site.is_dir()
    main = _soup(page).select_one("main")
    assert main is not None
    assert not main.select("img, picture, svg")
