"""Invariants the published wireframe sub-site must hold.

The wireframe pages make promises the Common Signal identity (v0.4) holds them
to: every working example is code the sample crate compiles and runs, the
release a page names is the release that crate pins, the logo is the supplied
artwork, byte for byte, the syntax colours are generated rather than drawn by
hand, every plate is the vendored scene with a complete poster that stands
without script, the home page keeps its sections in their order, a proposal is
labelled where it is named, scrolling code can be reached from the keyboard,
and legal pages carry no art. Each promise a template edit could quietly break
is asserted against the built tree here.

The ``built_site`` fixture in ``conftest.py`` runs the full ``bun run
build``. Running the samples themselves needs a Rust toolchain and the
network, so it is ``make wireframe-samples`` rather than a test here.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
import typing as typ
from pathlib import Path
from urllib.parse import SplitResult, unquote, urlsplit

import pytest
from bs4 import BeautifulSoup, Tag
from PIL import Image

from df12_pages.config import load_site_config
from df12_pages.jinja_highlight import highlight_code
from scripts import import_wireframe_plates
from scripts.generate_wireframe_pygments_css import STYLESHEET, build_css

if typ.TYPE_CHECKING:
    import collections.abc as cabc

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLIC = REPO_ROOT / "public"
PUBLIC_SITE = PUBLIC / "wireframe"
TEMPLATES = REPO_ROOT / "templates" / "wireframe"
SAMPLES = TEMPLATES / "samples"
STYLESHEET_HREF = "/wireframe/assets/styles/wireframe.css"
LEGAL_PAGES = ("privacy-policy", "terms-of-use", "code-of-conduct")
LOGOS = REPO_ROOT / "src" / "static" / "wireframe" / "assets" / "logos"
LOGO_HASHES = REPO_ROOT / "tests" / "fixtures" / "wireframe-logos.sha256"
VENDOR = REPO_ROOT / import_wireframe_plates.DESTINATION
TAGLINE = "What we connect, we should understand."
#: The home page's sections, by heading id, in the order they must keep.
HOME_SECTIONS = (
    "hero-title",
    "steps-title",
    "journey-title",
    "capabilities-title",
    "mxd-title",
    "install-title",
)
#: The journey's station anchors, which other pages and readers link to.
# The story's chapters in order, and the diagram projected in each.
STORY_CHAPTERS = (
    "prologue", "steward", "queues", "reservoir", "pressure",
    "passage", "decks", "guard", "coda",
)  # fmt: skip
STORY_DIAGRAMS = {
    "steward": "31",
    "queues": "32",
    "reservoir": "15",
    "pressure": "17",
    "decks": "33",
    "guard": "10",
}
STATIONS = (
    "input",
    "framing",
    "envelope",
    "reassembly",
    "deflection",
    "modulation",
    "dwell",
    "retrace",
)
#: The home page, fifteen content pages, and the three shared legal pages.
PUBLISHED_PAGES = 19
#: A floor on the sample panels checked, so a selector that stops matching
#: fails rather than passing vacuously.
MIN_SAMPLE_PANELS = 30
#: Likewise for the links to proposals: seven on the roadmap, and more beside.
MIN_RFC_LINKS = 10

#: daisyUI component names. daisyUI emits every component into the utilities
#: layer, so any of these as a class token would restyle the element and beat
#: the sub-site's components-layer rules; the partials use `wf-` names.
DAISY_COMPONENT_TOKENS = frozenset(
    {"btn", "badge", "card", "status", "steps", "step", "timeline", "hero", "menu"}
)

#: Delimiters Jinja would read inside an included sample. The samples are
#: included with {% include %}, which parses them as templates.
JINJA_DELIMITERS = ("{{", "}}", "{%", "%}", "{#", "#}")

#: An mdBook-style anchor line, in a Rust or TOML comment.
_ANCHOR_RE = re.compile(r"^\s*(?://|#)\s*ANCHOR(?:_END)?:")

pytestmark = pytest.mark.timeout(300)


def _site():  # noqa: ANN202 - the config model is internal to df12_pages
    """Return the wireframe sub-site's configuration."""
    return load_site_config(REPO_ROOT / "config" / "pages.yaml").sites["wireframe"]


def _pages() -> list[Path]:
    """Return every published wireframe page."""
    return sorted(PUBLIC_SITE.rglob("index.html"))


def _soup(page: Path) -> BeautifulSoup:
    """Parse a published page."""
    return BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")


def _configured_routes() -> dict[str, Path]:
    """Map every route the config declares to its published page."""
    config = load_site_config(REPO_ROOT / "config" / "pages.yaml")
    site = config.sites["wireframe"]
    output = REPO_ROOT / site.output_dir
    routes: dict[str, Path] = {site.base_path: output / "index.html"}
    slugs = [page.output_slug for page in site.content_pages]
    slugs += [
        config.shared_content[ref].output_slug for ref in site.shared_content_refs
    ]
    for slug in slugs:
        routes[f"{site.base_path}{slug}/"] = output / slug / "index.html"
    return routes


def _code_lines(text: str) -> list[str]:
    """Return ``text``'s lines with anchor markers dropped, each kept verbatim."""
    return [line for line in text.split("\n") if not _ANCHOR_RE.match(line)]


def _common_prefix(strings: list[str]) -> str:
    """Return the longest prefix every string in ``strings`` shares."""
    if not strings:
        return ""
    shortest, longest = min(strings), max(strings)
    for index, char in enumerate(shortest):
        if char != longest[index]:
            return shortest[:index]
    return shortest


def _dedented(lines: list[str]) -> list[str]:
    """Remove the indentation common to ``lines``' text, keeping every line.

    Unlike ``textwrap.dedent``, a whitespace-only line keeps its spaces, so a
    panel that blanked one, as the highlighter's own dedent does, no longer
    matches a raw string that holds them.
    """
    indents = [line[: len(line) - len(line.lstrip())] for line in lines if line.strip()]
    margin = _common_prefix(indents)
    return [line.removeprefix(margin) for line in lines]


def _panel_is_run_of(panel: str, source: str) -> bool:
    """Say whether a panel's code is consecutive lines of a sample, verbatim.

    Only what the excerpt macro and the highlighter remove is forgiven: anchor
    lines, the indentation common to the run, and the blank lines around it.
    Relative indentation, trailing spaces, and internal blank lines must
    match, so a changed space inside a raw string is a difference.
    """
    excerpt = _dedented(_code_lines(panel.strip("\n")))
    lines = _code_lines(source)
    width = len(excerpt)
    return any(excerpt) and any(
        _dedented(lines[start : start + width]) == excerpt
        for start in range(len(lines) - width + 1)
    )


def test_every_configured_route_is_published(built_site: Path) -> None:
    """Each route in the config has a page with one h1 and the site's chrome."""
    assert built_site.is_dir()
    routes = _configured_routes()
    assert len(routes) == PUBLISHED_PAGES, sorted(routes)
    for route, page in routes.items():
        assert page.is_file(), f"{route} is configured but {page} was not built"
        soup = _soup(page)
        assert len(soup.select("h1")) == 1, f"{route}: expected one h1"
        assert soup.select_one("header.wf-mast nav[aria-label='Primary']"), route
        assert soup.select_one("main#main-content"), route


def test_every_page_links_the_compiled_stylesheet(built_site: Path) -> None:
    """Each page links the one compiled sheet, which carries the theme."""
    assert built_site.is_dir()
    css = (PUBLIC_SITE / "assets" / "styles" / "wireframe.css").read_text(
        encoding="utf-8"
    )
    assert "wireframe" in css, "the compiled sheet lacks the daisyUI theme"
    assert ".wf-syntax" in css, "the Pygments block did not compile in"
    for page in _pages():
        hrefs = [
            link.get("href") for link in _soup(page).select("link[rel=stylesheet]")
        ]
        assert hrefs == [STYLESHEET_HREF], f"{page}: {hrefs}"


def _local_references(soup: BeautifulSoup) -> cabc.Iterator[tuple[Tag, SplitResult]]:
    """Yield each tag whose href or src stays on the site, with its parsed URL."""
    for tag in soup.select("[href], [src]"):
        if tag.name == "use":
            continue
        url = urlsplit(str(tag.get("href") or tag.get("src")))
        if not (url.scheme or url.netloc):
            yield tag, url


def _published_target(page: Path, url: SplitResult) -> Path:
    """Return the published file a local URL on *page* resolves to."""
    target = PUBLIC / unquote(url.path).lstrip("/") if url.path else page
    return target / "index.html" if target.is_dir() else target


def test_local_links_and_fragments_resolve(built_site: Path) -> None:
    """Every local href and src exists, and every fragment names an id."""
    assert built_site.is_dir()
    for page in _pages():
        soup = _soup(page)
        ids = [tag["id"] for tag in soup.select("[id]")]
        assert len(ids) == len(set(ids)), f"{page}: duplicate ids"
        for tag, url in _local_references(soup):
            target = _published_target(page, url)
            assert target.is_file(), f"{page}: {tag.name} points at {target}"
            if url.fragment and target.suffix == ".html":
                assert _soup(target).find(id=unquote(url.fragment)), (
                    f"{page}: no #{url.fragment} in {target}"
                )


def test_no_page_uses_a_daisyui_component_name(built_site: Path) -> None:
    """No class token on a published page is a daisyUI component name."""
    assert built_site.is_dir()
    for page in _pages():
        tokens = {
            token
            for tag in _soup(page).select("[class]")
            for token in tag.get_attribute_list("class")
        }
        clashes = tokens & DAISY_COMPONENT_TOKENS
        assert not clashes, f"{page} uses daisyUI component names {sorted(clashes)}"


def test_scrolling_regions_are_keyboard_reachable_and_labelled(
    built_site: Path,
) -> None:
    """Every code scroller and table scroller can be focused and is named."""
    assert built_site.is_dir()
    for page in _pages():
        for region in _soup(page).select(".wf-code__scroll, .wf-table-scroll"):
            assert region.get("tabindex") == "0", f"{page}: {region.get('class')}"
            assert region.get("role") == "region", f"{page}: {region.get('class')}"
            assert region.get("aria-label"), f"{page}: unlabelled scroll region"


def test_every_sample_panel_is_a_run_of_its_sample(built_site: Path) -> None:
    """A panel naming a sample shows consecutive lines of that file, verbatim.

    This is what makes "working example" true on the page: the panel is cut
    from a file ``make wireframe-samples`` compiles and runs, not retyped.
    """
    assert built_site.is_dir()
    checked = 0
    for page in _pages():
        for panel in _soup(page).select("[data-wf-sample]"):
            sample = SAMPLES / str(panel["data-wf-sample"])
            assert sample.is_file(), f"{page}: no sample {sample}"
            code = panel.select_one("pre")
            assert isinstance(code, Tag), f"{page}: sample panel without code"
            excerpt = code.get_text()
            assert excerpt.strip(), f"{page}: empty panel for {sample.name}"
            assert _panel_is_run_of(excerpt, sample.read_text(encoding="utf-8")), (
                f"{page}: the panel for {panel['data-wf-sample']} is not a run "
                f"of lines from that file: {excerpt.strip().splitlines()[:3]}"
            )
            kind = panel.select_one(".wf-code__kind")
            assert kind is not None, f"{page}: unlabelled sample panel"
            assert kind.get_text(strip=True) == "Working example", page
            checked += 1
    assert checked >= MIN_SAMPLE_PANELS, (
        f"expected the sample panels to be checked, saw {checked}"
    )


#: A sample with a Rust raw string, whose leading and trailing spaces are part
#: of the value. Written with explicit newlines so no editor trims the space.
_RAW_STRING_SAMPLE = (
    "fn main() {\n"
    "    // ANCHOR: body\n"
    '    let text = r#"first \n'
    '  second"#;\n'
    "\n"
    '    println!("{text}");\n'
    "    // ANCHOR_END: body\n"
    "}\n"
)


def _rendered_panel(excerpt: str) -> str:
    """Return the text a reader sees once ``excerpt`` is highlighted."""
    html = highlight_code(excerpt, "rust", "wf-syntax")
    code = BeautifulSoup(str(html), "html.parser").select_one("pre")
    assert isinstance(code, Tag)
    return code.get_text()


@pytest.mark.parametrize(
    ("excerpt", "matches"),
    [
        pytest.param(
            '    let text = r#"first \n  second"#;\n\n    println!("{text}");',
            True,
            id="unchanged",
        ),
        pytest.param(
            '    let text = r#"first \n second"#;\n\n    println!("{text}");',
            False,
            id="raw-string-indent",
        ),
        pytest.param(
            '    let text = r#"first\n  second"#;\n\n    println!("{text}");',
            False,
            id="raw-string-trailing-space",
        ),
        pytest.param(
            '    let text = r#"first \n  second"#;\n    println!("{text}");',
            False,
            id="blank-line-dropped",
        ),
    ],
)
def test_a_panel_is_held_to_its_sample_verbatim(excerpt: str, matches: bool) -> None:  # noqa: FBT001 - parametrized expectation
    """A panel matches its sample only when the run's relative layout is kept."""
    assert _panel_is_run_of(_rendered_panel(excerpt), _RAW_STRING_SAMPLE) is matches


@pytest.mark.parametrize(
    ("blank", "matches"),
    [
        pytest.param("", True, id="empty-line"),
        pytest.param("  ", False, id="whitespace-only-line"),
    ],
)
def test_a_blanked_line_in_a_raw_string_is_a_difference(
    blank: str,
    matches: bool,  # noqa: FBT001 - parametrized expectation
) -> None:
    """The highlighter's dedent blanks a whitespace-only line, which is lossy."""
    body = f'    let text = r#"first\n{blank}\nsecond"#;'
    sample = f"fn main() {{\n    // ANCHOR: body\n{body}\n    // ANCHOR_END: body\n}}\n"
    assert _panel_is_run_of(_rendered_panel(body), sample) is matches


def test_every_anchor_a_panel_names_exists() -> None:
    """Each ``code.code(file, anchor)`` call names an anchor in that file."""
    call = re.compile(r"code\.code\('([^']+)', '([^']+)'")
    calls = [
        match.groups()
        for template in TEMPLATES.rglob("*.jinja")
        for match in call.finditer(template.read_text(encoding="utf-8"))
    ]
    assert calls, "no sample panels found in the templates"
    for file, anchor in calls:
        text = (SAMPLES / file).read_text(encoding="utf-8")
        assert f"ANCHOR: {anchor}\n" in text, f"{file} has no anchor {anchor}"
        assert f"ANCHOR_END: {anchor}\n" in text, f"{file} never closes {anchor}"


def test_samples_carry_no_jinja_delimiters() -> None:
    """Every sample file survives {% include %} unchanged."""
    files = [path for path in SAMPLES.rglob("*") if path.is_file()]
    files = [path for path in files if "target" not in path.relative_to(SAMPLES).parts]
    assert files, "the sample crate is missing"
    for path in files:
        text = path.read_text(encoding="utf-8")
        found = [delimiter for delimiter in JINJA_DELIMITERS if delimiter in text]
        assert not found, f"{path.relative_to(REPO_ROOT)} contains {found}"


def test_the_sample_crate_pins_the_documented_release() -> None:
    """The crate the samples compile in depends on the release pages name."""
    manifest = tomllib.loads((SAMPLES / "Cargo.toml").read_text(encoding="utf-8"))
    template_vars = _site().template_vars
    release = template_vars["wireframe_version"]
    assert manifest["dependencies"]["wireframe"]["version"] == f"={release}"
    assert template_vars["wireframe_tag"] == f"v{release}"
    lock = tomllib.loads((SAMPLES / "Cargo.lock").read_text(encoding="utf-8"))
    locked = {package["name"]: package for package in lock["package"]}
    assert locked["wireframe"]["version"] == release
    assert ("source" in locked["wireframe"]) == template_vars["wireframe_published"], (
        "at publication, flip wireframe_published and relock against the crate; "
        "see docs/wireframe-site.md"
    )


@pytest.mark.usefixtures("built_site")
def test_the_logo_is_the_supplied_artwork() -> None:
    """Every page's brand mark is the keyed logotype, not a redrawn SVG."""
    logos = PUBLIC_SITE / "assets/logos"
    for name in ("lockup-480.webp", "lockup-800.webp", "wordmark-1400.webp"):
        with Image.open(logos / name) as image:
            assert image.mode == "RGBA", f"{name} lost its keyed alpha"
    for page in _pages():
        soup = _soup(page)
        for brand in soup.select(".wf-brand img"):
            src = str(brand.get("src", ""))
            assert src.startswith("/wireframe/assets/logos/lockup-"), page
        assert not soup.select('img[src$=".svg"][src*="/logos/"]'), (
            f"{page} still draws a logo from SVG"
        )


def test_the_protected_logos_are_unchanged() -> None:
    """The supplied logo, symbol, and favicons match their recorded bytes.

    The identity keeps them exactly as supplied: not redrawn, recoloured,
    cropped, or re-encoded. A changed file fails here by name.
    """
    recorded: dict[str, str] = {}
    for line in LOGO_HASHES.read_text(encoding="utf-8").splitlines():
        digest, name = line.split(maxsplit=1)
        recorded[name] = digest
    assert set(recorded) == {path.name for path in LOGOS.iterdir()}
    for name, digest in recorded.items():
        actual = hashlib.sha256((LOGOS / name).read_bytes()).hexdigest()
        assert actual == digest, f"{name} differs from the supplied artwork"


def test_the_vendored_plates_match_their_provenance() -> None:
    """The plate runtime and posters are the recorded build of the pin.

    ``make check-wireframe-plates`` rebuilds from source; this cheaper check
    holds the committed files to the record that build wrote.
    """
    lines = (VENDOR / "PROVENANCE.txt").read_text(encoding="utf-8").splitlines()
    assert f"commit {import_wireframe_plates.PIN}" in lines
    patches = [line.split() for line in lines if line.startswith("patch ")]
    files = [line.split() for line in lines if line.startswith("file ")]
    assert patches, "the local patch is not recorded"
    for _, digest, path in patches:
        actual = hashlib.sha256((REPO_ROOT / path).read_bytes()).hexdigest()
        assert actual == digest, f"{path} changed since the plates were built"
    recorded = {name for _, _, name in files}
    expected = {"wireframe-plate.js", "three-LICENSE.txt"} | {
        f"posters/{plate}.webp" for plate in import_wireframe_plates.POSTERS
    }
    assert recorded == expected
    for _, digest, name in files:
        actual = hashlib.sha256((VENDOR / name).read_bytes()).hexdigest()
        assert actual == digest, f"{name} differs from the recorded build"


def test_redrawn_plates_carry_their_rendered_stills() -> None:
    """A plate a local patch redraws or adds shows the still rendered for it.

    The source's poster pictures the scene before the patch, so the importer
    swaps in the still ``make wireframe-posters`` rendered, records it, and
    vendors it byte for byte.
    """
    lines = (VENDOR / "PROVENANCE.txt").read_text(encoding="utf-8").splitlines()
    stills = [line.split() for line in lines if line.startswith("poster ")]
    rendered = {path.stem for path in import_wireframe_plates.OVERRIDES.glob("*.webp")}
    assert rendered, "no rendered stills are committed"
    assert {Path(path).stem for _, _, path in stills} == rendered
    for _, digest, path in stills:
        still = REPO_ROOT / path
        assert hashlib.sha256(still.read_bytes()).hexdigest() == digest, path
        vendored = VENDOR / "posters" / still.name
        assert vendored.read_bytes() == still.read_bytes(), still.name
        with Image.open(still) as image:
            assert image.size == (929, 494), still.name


def test_every_vendored_poster_is_shown_and_every_plate_vendored(
    built_site: Path,
) -> None:
    """The pages show exactly the plates the import vendors."""
    assert built_site.is_dir()
    shown = {
        str(figure["data-wf-plate"])
        for page in _pages()
        for figure in _soup(page).select("[data-wf-plate]")
    }
    assert shown == set(import_wireframe_plates.POSTERS)


def test_a_plate_is_whole_without_script(built_site: Path) -> None:
    """Every plate is a poster, a caption, and controls the script reveals.

    No live element is in the markup, so nothing renders until plates.js
    decides it may; the controls start hidden, so a browser without the
    script is never offered a button that does nothing.
    """
    assert built_site.is_dir()
    for page in _pages():
        soup = _soup(page)
        assert not soup.select("wireframe-plate"), f"{page}: a live plate in markup"
        for figure in soup.select("figure.wf-plate"):
            plate = str(figure["data-wf-plate"])
            poster = figure.select_one(
                "[data-wf-plate-stage] img[data-wf-plate-poster]"
            )
            assert poster is not None, f"{page}: plate {plate} has no poster"
            assert str(poster["src"]).endswith(f"/posters/{plate}.webp"), page
            controls = figure.select_one("[data-wf-plate-controls]")
            assert controls is not None
            assert controls.has_attr("hidden"), f"{page}: plate {plate} controls"
            caption = figure.select_one("figcaption")
            assert caption is not None
            title = caption.select_one(".wf-plate__title")
            assert title is not None
            assert title.get_text(strip=True), f"{page}: plate {plate} untitled"
            for button in controls.select("button"):
                assert button.get("type") == "button"
                assert button.get("aria-describedby") == title["id"]
            assert figure.get("data-wf-plate-runtime") == (
                "/wireframe/assets/vendor/plates/wireframe-plate.js"
            )


def test_the_home_page_keeps_its_sections_in_order(built_site: Path) -> None:
    """The identity restyles the home page in place; it does not reorder it."""
    assert built_site.is_dir()
    soup = _soup(PUBLIC_SITE / "index.html")
    sections = [
        str(section["aria-labelledby"])
        for section in soup.select("main > section[aria-labelledby]")
    ]
    assert tuple(sections) == HOME_SECTIONS
    stations = [stop["id"] for stop in soup.select(".wf-track__stop")]
    assert stations == [f"station-{station}" for station in STATIONS]
    hero = soup.select_one(".wf-hero figure.wf-plate")
    assert hero is not None
    assert hero["data-wf-plate"] == "27"
    assert hero.has_attr("data-wf-plate-eager")
    panels = soup.select(".wf-steps__grid > li")
    assert len(panels) == len(("messages", "app", "reduction"))
    assert panels[2].select_one("[data-wf-plate='28']") is not None
    assert len(panels[0].select("[data-wf-sample]")) == 1
    assert len(panels[1].select("[data-wf-sample]")) == 1
    assert soup.select_one(".wf-world") is None, "the scope section was removed"
    flythrough = soup.select_one(".wf-flythrough [data-wf-plate]")
    assert flythrough is not None
    assert flythrough["data-wf-plate"] == "29"
    assert soup.select_one("main > .wf-tagline") is not None


def test_the_story_tells_each_work_and_says_what_ships(built_site: Path) -> None:
    """Every chapter of the story is a scene that ends by saying its status.

    The city must never claim more than the code, so each chapter after the
    prologue carries a status line, and a chapter about a proposal says so
    and links it.
    """
    assert built_site.is_dir()
    soup = _soup(PUBLIC_SITE / "commons" / "index.html")
    scenes = soup.select("main section.wf-scene")
    assert [str(scene["id"]) for scene in scenes] == list(STORY_CHAPTERS)
    for scene in scenes:
        heading = soup.find(id=f"{scene['id']}-title")
        assert heading is not None, scene["id"]
        assert scene["aria-labelledby"] == heading["id"]
        backdrop = scene.select_one("figure.wf-plate--scene")
        assert backdrop is not None, f"{scene['id']} has no backdrop plate"
    for chapter, diagram in STORY_DIAGRAMS.items():
        projected = soup.select_one(f"#{chapter} figure.wf-plate--projection")
        assert projected is not None, chapter
        assert projected["data-wf-plate"] == diagram
    for chapter in STORY_CHAPTERS[1:-1]:
        status = soup.select_one(f"#{chapter} .wf-scene__status")
        assert status is not None, f"{chapter} does not say what ships"
    for chapter in ("decks", "guard"):
        status = soup.select_one(f"#{chapter} .wf-scene__status--proposed")
        assert status is not None
        assert "Proposed" in status.get_text(" ")
        assert status.select_one("a[href*='/docs/rfcs/']") is not None


def test_element_ids_are_unique_on_every_page(built_site: Path) -> None:
    """A plate shown twice, or a scene and its diagram, never repeat an ID."""
    assert built_site.is_dir()
    for page in _pages():
        ids = [str(tag["id"]) for tag in _soup(page).select("[id]")]
        repeated = sorted({value for value in ids if ids.count(value) > 1})
        assert not repeated, f"{page}: repeated IDs {repeated}"


def test_the_marque_and_tagline_are_text(built_site: Path) -> None:
    """Common Signal leads the hero; the exact tagline closes the page as text."""
    assert built_site.is_dir()
    soup = _soup(PUBLIC_SITE / "index.html")
    hero = soup.select_one(".wf-hero")
    assert hero is not None
    assert "Common Signal" in hero.get_text(" ")
    assert TAGLINE not in hero.get_text(" ")
    strip = soup.select_one(".wf-tagline")
    assert strip is not None
    text = strip.get_text(strip=True)
    assert "we\N{NO-BREAK SPACE}should" in text, "the closing words stay together"
    assert text.replace("\N{NO-BREAK SPACE}", " ") == TAGLINE
    assert len(soup.select("h1")) == 1
    wordmark = soup.select_one("h1 img")
    assert wordmark is not None
    assert wordmark["alt"] == "wireframe"


def test_a_proposal_is_labelled_where_it_is_named(built_site: Path) -> None:
    """Every link to an RFC sits in a block that says the RFC is proposed."""
    assert built_site.is_dir()
    checked = 0
    for page in _pages():
        for link in _soup(page).select("a[href*='/docs/rfcs/']"):
            holder = link.find_parent(["li", "aside", "div", "figcaption", "p"])
            while holder is not None and "Proposed" not in holder.get_text(" "):
                holder = holder.find_parent(["li", "aside", "div", "section", "figure"])
            assert holder is not None, f"{page}: {link['href']} is not labelled"
            checked += 1
    assert checked >= MIN_RFC_LINKS, f"expected the RFC links checked, saw {checked}"


def test_the_retired_scope_is_gone(built_site: Path) -> None:
    """No page draws with the old scope, its glitch, or the old palette's art."""
    assert built_site.is_dir()
    for page in _pages():
        text = page.read_text(encoding="utf-8")
        for retired in ("data-wf-scope", "wf-glitch", "scope.js", "/assets/images/"):
            assert retired not in text, f"{page} still uses {retired}"


def test_the_syntax_partial_is_generated() -> None:
    """The committed syntax colours match SignalStyle."""
    assert STYLESHEET.read_text(encoding="utf-8") == build_css(), (
        f"{STYLESHEET} is stale; rerun scripts/generate_wireframe_pygments_css.py"
    )


def test_images_declare_dimensions_and_alt(built_site: Path) -> None:
    """Every image states its size, carries alt text, and is published."""
    assert built_site.is_dir()
    for page in _pages():
        for image in _soup(page).select("img"):
            assert image.get("width"), f"{page}: {image} has no width"
            assert image.get("height"), f"{page}: {image} has no height"
            assert image.has_attr("alt"), f"{page}: {image.get('src')}"
            src = str(image["src"])
            assert (PUBLIC / src.lstrip("/")).is_file(), f"{page}: {src}"


@pytest.mark.parametrize("slug", LEGAL_PAGES)
def test_legal_pages_carry_no_art(built_site: Path, slug: str) -> None:
    """A legal notice shows no plates and no diagram, only its text."""
    assert built_site.is_dir()
    soup = _soup(PUBLIC_SITE / slug / "index.html")
    main = soup.select_one("main")
    assert main is not None
    assert not main.select("img, svg, figure"), f"{slug} carries art"
    assert soup.select_one(".wf-legal"), f"{slug} lacks its body"


def test_rails_list_the_sections_of_their_page(built_site: Path) -> None:
    """An article's contents list names its sections, in order."""
    assert built_site.is_dir()
    for page in _pages():
        soup = _soup(page)
        rail = soup.select_one(".wf-aside__rail nav[aria-label='On this page']")
        if rail is None:
            continue
        listed = [a["href"] for a in rail.select("a")]
        article = soup.select_one(".wf-article")
        assert article is not None
        sections = [f"#{section['id']}" for section in article.select("section h2")]
        assert listed == sections, f"{page}: {listed} / {sections}"


def test_every_guide_is_listed_and_configured(built_site: Path) -> None:
    """The guide index lists each configured guide exactly once, in order."""
    assert built_site.is_dir()
    configured = [
        f"/wireframe/{page.output_slug}/"
        for page in _site().content_pages
        if page.output_slug.startswith("guides/")
    ]
    index = _soup(PUBLIC_SITE / "guides" / "index.html")
    listed = [a["href"] for a in index.select(".wf-route-list a")]
    assert listed == configured


def test_pages_load_their_scripts(built_site: Path) -> None:
    """Every page loads the copy and plate scripts, both classic and deferred.

    The plate script returns at once on a page without plates. The plate
    runtime is not a script tag: plates.js imports it on demand, so a page
    whose plates stay posters never fetches it.
    """
    assert built_site.is_dir()
    expected = ["/wireframe/assets/js/copy-code.js", "/wireframe/assets/js/plates.js"]
    for page in _pages():
        soup = _soup(page)
        scripts = soup.select("script[src]")
        assert [script.get("src") for script in scripts] == expected, page
        assert all(script.has_attr("defer") for script in scripts), page
        assert not any(script.get("type") == "module" for script in scripts), page
    for name in ("copy-code.js", "plates.js"):
        assert (PUBLIC_SITE / "assets" / "js" / name).is_file()


#: A 0.x release, with any prerelease identifiers (``0.4.0-alpha1``), or its
#: tag (``v0.4.0-alpha1``); only the version is captured. The guards keep it
#: from starting inside a longer number, from stopping short of an
#: identifier, and from taking a sentence's closing full stop.
_VERSION_RE = re.compile(
    r"(?<![\w.-])v?(0\.\d+\.\d+(?:-[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?)(?![\w-]|\.\w)"
)


def _unexpected_versions(text: str, allowed: cabc.Set[str]) -> set[str]:
    """Return each complete version ``text`` names, or tags, that ``allowed`` lacks."""
    return set(_VERSION_RE.findall(text)) - allowed


@pytest.mark.parametrize(
    ("text", "unexpected"),
    [
        pytest.param("Add wireframe 0.4.0-alpha1.", set(), id="documented"),
        pytest.param(
            "Add wireframe 0.4.0-alpha2.", {"0.4.0-alpha2"}, id="other-prerelease"
        ),
        pytest.param("Add wireframe 0.4.0 today.", {"0.4.0"}, id="bare-release"),
        pytest.param("Then 0.4.0-alpha1.2 ships.", {"0.4.0-alpha1.2"}, id="dotted"),
        pytest.param("Check out v0.4.0-alpha1 first.", set(), id="documented-tag"),
        pytest.param(
            "Check out v0.4.0-alpha2 first.", {"0.4.0-alpha2"}, id="other-tag"
        ),
    ],
)
def test_a_version_is_compared_whole(text: str, unexpected: set[str]) -> None:
    """A prerelease is part of the version, so another one is not allowed."""
    assert _unexpected_versions(text, {"0.4.0-alpha1"}) == unexpected


def test_pages_name_only_the_documented_release(built_site: Path) -> None:
    """A version on a page is the documented release or a named exception.

    The roadmap is skipped, since it names other releases throughout. Elsewhere
    0.3.0 appears where a page speaks of migrating from it or of mxd, which
    moves on its own schedule. Versions are compared whole, prerelease
    included, so ``0.4.0-alpha2`` is not mistaken for ``0.4.0-alpha1``.
    """
    assert built_site.is_dir()
    template_vars = _site().template_vars
    allowed = {
        template_vars["wireframe_version"],
        template_vars["mxd_wireframe_version"],
        "0.3.0",  # the release the migration guide starts from
        "0.1.89",  # async-trait, in the sample crate's dependencies
        "0.3.31",  # futures, likewise
        "0.7.16",  # tokio-util's floor, likewise
    }
    for page in _pages():
        if page.parent.name == "roadmap":
            continue
        main = _soup(page).select_one("main")
        assert main is not None
        found = _unexpected_versions(main.get_text(" "), allowed)
        assert not found, f"{page}: names {sorted(found)}"
