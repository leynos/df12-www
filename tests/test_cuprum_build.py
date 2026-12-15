"""Invariants the published Cuprum sub-site must hold.

The Cuprum pages make promises the design language holds them to: code is
real and pinned to a commit, previews say they are previews, figures and
route maps point at things that exist, and fictional municipal marks stay off
legal notices. Each promise that a template edit could quietly break is
asserted against the built tree here.

The ``built_site`` fixture in ``conftest.py`` runs the full ``bun run
build``, so a missing page or stylesheet fails the suite rather than
skipping it.
"""

from __future__ import annotations

import json
import re
import typing as typ
from pathlib import Path

import pytest
from bs4 import BeautifulSoup, Tag
from minijinja import Environment, TemplateError

from df12_pages.config import load_site_config
from df12_pages.templating import template_environment

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLIC_CUPRUM = REPO_ROOT / "public" / "cuprum"
CUPRUM_TEMPLATES = REPO_ROOT / "templates" / "cuprum"
COMPILED_STYLESHEET = PUBLIC_CUPRUM / "assets" / "styles" / "cuprum.css"
LEGAL_PAGES = ("privacy-policy", "terms-of-use", "code-of-conduct")
#: The home page, eight content pages, and the three shared legal pages.
MIN_PUBLISHED_PAGES = 12

#: daisyUI component names. daisyUI emits every component into the utilities
#: layer, so any of these as a class token would restyle the element and beat
#: the sub-site's components-layer rules; the partials use `cu-` names instead.
DAISY_COMPONENT_TOKENS = frozenset(
    {"btn", "badge", "card", "status", "steps", "step", "timeline", "hero", "menu"}
)

_CLASS_ATTR_RE = re.compile(r'class="([^"]*)"')


def _site_vars() -> dict[str, object]:
    """Return the Cuprum sub-site's template variables from the config."""
    config = load_site_config(REPO_ROOT / "config" / "pages.yaml")
    return config.sites["cuprum"].template_vars


def _pages() -> list[Path]:
    """Return every published Cuprum page."""
    return sorted(PUBLIC_CUPRUM.rglob("index.html"))


def _soup(page: Path) -> BeautifulSoup:
    """Parse a published page."""
    return BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")


def _classes(element: Tag) -> set[str]:
    """Return an element's class tokens as a set."""
    value = element.get("class")
    if isinstance(value, list):
        return set(value)
    return set(str(value or "").split())


def _attr(tag: Tag, name: str) -> str:
    """Return a single-valued attribute as a string."""
    value = tag.get(name)
    assert isinstance(value, str), f"expected one {name!r} value on {tag.name}"
    return value


@pytest.mark.timeout(300)
def test_stylesheet_is_compiled_with_theme_and_syntax(built_site: Path) -> None:
    """The build emits the Cuprum sheet with its tokens and Pygments rules."""
    assert built_site.is_dir()
    assert COMPILED_STYLESHEET.is_file(), "is build:css:cuprum wired into build:css?"
    css = COMPILED_STYLESHEET.read_text(encoding="utf-8")
    for marker in ("--color-copper-text", ".cuprum-syntax .k", ".cu-page-head"):
        assert marker in css, f"compiled sheet is missing {marker!r}"


@pytest.mark.timeout(300)
def test_every_page_links_the_compiled_stylesheet(built_site: Path) -> None:
    """Every page loads the compiled sheet and not the Pygments source."""
    assert built_site.is_dir()
    pages = _pages()
    assert len(pages) >= MIN_PUBLISHED_PAGES, f"expected pages under {PUBLIC_CUPRUM}"
    for page in pages:
        hrefs = [link["href"] for link in _soup(page).select('link[rel="stylesheet"]')]
        assert hrefs == ["/cuprum/assets/styles/cuprum.css"], f"{page}: {hrefs}"


@pytest.mark.timeout(300)
def test_no_page_uses_a_daisyui_component_name(built_site: Path) -> None:
    """Class names stay clear of daisyUI's utilities-layer components."""
    assert built_site.is_dir()
    for page in _pages():
        tokens = {
            token
            for attr in _CLASS_ATTR_RE.findall(page.read_text(encoding="utf-8"))
            for token in attr.split()
        }
        clashes = tokens & DAISY_COMPONENT_TOKENS
        assert not clashes, f"{page} uses daisyUI component names {sorted(clashes)}"


@pytest.mark.timeout(300)
def test_code_regions_are_keyboard_reachable_and_labelled(built_site: Path) -> None:
    """Every scrolling code or output region can be focused and is named."""
    assert built_site.is_dir()
    for page in _pages():
        regions = _soup(page).select(
            ".code-scroll, .cu-output__body, .cu-slip__body, .cu-matrix-wrap"
        )
        for region in regions:
            assert region.get("tabindex") == "0", f"{page}: {region.get('class')}"
            assert region.get("role") == "region", f"{page}: {region.get('class')}"
            assert region.get("aria-label") or region.get("aria-labelledby"), (
                f"{page}: unlabelled scroll region {region.get('class')}"
            )


@pytest.mark.timeout(300)
def test_install_slips_take_the_paper_variant_only_where_asked(
    built_site: Path,
) -> None:
    """The migration guide's slip sits on paper; the default slip stays dark.

    ``ui.install_slip(..., paper=true)`` adds exactly ``cu-slip--paper``,
    which the paper ground needs for its label contrast, and the default call
    emits ``cu-slip`` alone.
    """
    assert built_site.is_dir()
    migrate = _soup(PUBLIC_CUPRUM / "docs" / "guides" / "migrate" / "index.html")
    paper = migrate.select(".cu-slip")
    assert paper, "expected an install slip on the migration guide"
    assert all(_classes(slip) == {"cu-slip", "cu-slip--paper"} for slip in paper)
    started = _soup(PUBLIC_CUPRUM / "getting-started" / "index.html")
    default = started.select(".cu-slip")
    assert default, "expected install slips on the getting-started page"
    assert all(_classes(slip) == {"cu-slip"} for slip in default)
    for slip in (*paper, *default):
        assert slip.select_one(".cu-slip__command"), "a slip without its command"


@pytest.mark.timeout(300)
def test_install_commands_pin_the_verified_release(built_site: Path) -> None:
    """Install commands pin the documented release, and nothing installs Setwork.

    The documented release is a pre-release, which pip and uv skip unless it
    is named, so an unpinned `pip install cuprum` would install something the
    pages do not describe. Setwork has no package at all; a placeholder
    install would be a promise.
    """
    assert built_site.is_dir()
    release = str(_site_vars()["cuprum_pypi"])
    assert re.fullmatch(r"\d+\.\d+\.\d+((a|b|rc)\d+)?", release), (
        "cuprum_pypi must be a normalized PEP 440 version"
    )
    commands = [
        command.get_text()
        for page in _pages()
        for command in _soup(page).select(".cu-slip__command")
    ]
    assert commands, "expected install slips on the published pages"
    for command in commands:
        assert command.endswith(f"cuprum=={release}"), f"unpinned install: {command}"
    for page in _pages():
        text = page.read_text(encoding="utf-8")
        assert "install setwork" not in text, f"{page} offers to install Setwork"


@pytest.mark.timeout(300)
def test_route_maps_point_at_sections_on_the_page(built_site: Path) -> None:
    """Every route-map link targets a section that exists, in order.

    The strip and the phone drop-down render from one list, so they must
    name the same sections in the same order.
    """
    assert built_site.is_dir()
    for page in _pages():
        soup = _soup(page)
        targets = [_attr(a, "href") for a in soup.select(".cu-routemap__list a")]
        menu = [_attr(a, "href") for a in soup.select(".cu-routemap__menu-list a")]
        assert menu == targets, f"{page}: the drop-down and the strip disagree"
        for number, target in enumerate(targets, start=1):
            section = soup.select_one(target)
            assert section is not None, f"{page}: {target} has no section"
            kicker = section.select_one(".cu-kicker")
            assert kicker is not None
            assert kicker.get_text().startswith(f"{number:02d} "), (
                f"{page}: {target} is numbered {kicker.get_text()!r}"
            )


@pytest.mark.timeout(300)
def test_only_published_examples_have_pages(built_site: Path) -> None:
    """Pending job sheets are listed, never linked, and have no page."""
    assert built_site.is_dir()
    index = _soup(PUBLIC_CUPRUM / "examples" / "index.html")
    for card in index.select(".cu-card--pending"):
        assert card.select_one("a") is None, "a pending example must not link"
    hrefs = {_attr(a, "href") for a in index.select(".cu-card__title a")}
    linked = {href for href in hrefs if href.startswith("/cuprum/examples/")}
    assert linked, "expected published examples on the index"
    for href in linked:
        assert (REPO_ROOT / "public" / href.strip("/") / "index.html").is_file(), href


@pytest.mark.timeout(300)
def test_seal_stays_off_legal_pages(built_site: Path) -> None:
    """The fictional crest appears in the chrome, but never on a legal notice."""
    assert built_site.is_dir()
    for page in _pages():
        seals = _soup(page).select("svg.cu-seal")
        is_legal = page.parent.name in LEGAL_PAGES
        if is_legal:
            assert not seals, f"{page} is a legal notice and carries a seal"
        else:
            assert seals, f"{page} should carry the colophon seal"
        for seal in seals:
            assert seal.get("aria-hidden") == "true", f"{page}: seal is decorative"


@pytest.mark.timeout(300)
def test_the_quote_citation_leads_with_the_cat_face(built_site: Path) -> None:
    """Copper's byline keeps its decorative cat before the name.

    The icon is drawn by the shared ``icon`` macro, which marks every icon
    ``aria-hidden``; asserting both the order and the hiding here keeps a
    template edit from dropping the face or exposing it to a screen reader.
    """
    assert built_site.is_dir(), "the site was not built, so the home page is absent"
    cite = _soup(PUBLIC_CUPRUM / "index.html").select_one(
        "blockquote.cu-renegade__quote cite"
    )
    assert cite is not None, "the quote card lost its citation"
    icon = cite.select_one("svg")
    assert icon is not None, "the cat face is gone from the byline"
    assert icon.get("aria-hidden") == "true", "a decorative icon must be hidden"
    assert cite.get_text(strip=True) == "Copper, senior pipeline dispatcher", (
        "the citation text beside the cat face changed"
    )
    # ``Tag.__eq__`` compares markup, so an identical icon elsewhere would
    # match; the identity check keeps the order assertion about this node.
    icon_at, label_at = (
        index
        for index, node in enumerate(cite.contents)
        if node is icon or (isinstance(node, str) and node.strip())
    )
    assert icon_at < label_at, "the cat face must come first"


@pytest.mark.timeout(300)
def test_images_declare_dimensions_and_alt(built_site: Path) -> None:
    """Every image reserves its box and states an alternative, even if empty."""
    assert built_site.is_dir()
    for page in _pages():
        for image in _soup(page).select("img"):
            assert image.has_attr("alt"), f"{page}: {image.get('src')} has no alt"
            assert image.get("width"), f"{page}: {image.get('src')} has no width"
            assert image.get("height"), f"{page}: {image.get('src')} has no height"
            src = _attr(image, "src")
            source = REPO_ROOT / "public" / src.lstrip("/")
            assert source.is_file(), f"{page}: {src} is not published"


@pytest.mark.timeout(300)
def test_previews_say_so_in_their_heading(built_site: Path) -> None:
    """Preview pages carry their status in words at the top, not only colour."""
    assert built_site.is_dir()
    expectations = {
        "internals/rust-extension": "Technical preview",
        "setwork": "Proposed",
    }
    for slug, word in expectations.items():
        head = _soup(PUBLIC_CUPRUM / slug / "index.html").select_one(".cu-page-head")
        assert head is not None
        statuses = [s.get_text(strip=True) for s in head.select(".cu-status")]
        assert word in statuses, f"/cuprum/{slug}/ header statuses: {statuses}"


@pytest.mark.timeout(300)
def test_engraving_masks_are_published(built_site: Path) -> None:
    """Every mask the compiled sheet names is a published file.

    The skyline and the town hall are CSS masks, not images, so a missing
    file leaves an invisible box rather than a broken-image icon.
    """
    assert built_site.is_dir()
    css = COMPILED_STYLESHEET.read_text(encoding="utf-8")
    masks = set(re.findall(r'mask-image:url\("?(/cuprum/[^")]+)"?\)', css))
    assert any("town-hall" in mask for mask in masks), sorted(masks)
    for mask in masks:
        assert (REPO_ROOT / "public" / mask.lstrip("/")).is_file(), mask


#: The docs landing, the API index, and the nine guides each carry a plate.
MIN_PLATED_PAGES = 11
_PLATE_MASK_RE = re.compile(r"--cu-plate-mask:\s*url\('([^']+)'\)")


@pytest.mark.timeout(300)
def test_docs_pages_carry_captioned_plates(built_site: Path) -> None:
    """The landing, API index, and every guide carry a plate that is published.

    A plate's drawing is a CSS mask named in its own style attribute, so a
    wrong path leaves an empty box that no image check would notice.
    """
    assert built_site.is_dir()
    docs = PUBLIC_CUPRUM / "docs"
    pages = [docs / "index.html", docs / "api" / "index.html"]
    pages += sorted((docs / "guides").glob("*/index.html"))
    assert len(pages) >= MIN_PLATED_PAGES, [str(page) for page in pages]
    seen: set[str] = set()
    for page in pages:
        plate = _soup(page).select_one("figure.cu-plate")
        assert plate is not None, f"{page} has no plate"
        art = plate.select_one(".cu-plate__art")
        assert art is not None
        assert _attr(art, "aria-hidden") == "true", f"{page}: drawing is exposed"
        caption = plate.select_one("figcaption")
        assert caption is not None
        assert caption.get_text(strip=True), f"{page}: plate has no caption"
        match = _PLATE_MASK_RE.search(_attr(art, "style"))
        assert match, f"{page}: plate names no mask"
        mask = match.group(1)
        assert (REPO_ROOT / "public" / mask.lstrip("/")).is_file(), mask
        assert mask not in seen, f"{mask} is used twice"
        seen.add(mask)


def _api_groups() -> list[dict[str, object]]:
    """Return the generated API reference data the docs pages render."""
    text = (REPO_ROOT / "templates" / "cuprum" / "data" / "api.jinja").read_text(
        encoding="utf-8"
    )
    start = text.index("{% set api_groups = ") + len("{% set api_groups = ")
    end = text.index(" %}\n{% set api_source")
    return typ.cast("list[dict[str, object]]", json.loads(text[start:end]))


@pytest.mark.timeout(300)
def test_api_reference_publishes_every_exported_name(built_site: Path) -> None:
    """Each generated entry has one anchor, on its own group's page."""
    assert built_site.is_dir()
    for group in _api_groups():
        page = PUBLIC_CUPRUM / "docs" / "api" / str(group["slug"]) / "index.html"
        soup = _soup(page)
        ids = [_attr(article, "id") for article in soup.select("article.cu-api__entry")]
        entries = typ.cast("list[dict[str, object]]", group["entries"])
        assert ids == [entry["name"] for entry in entries], f"{page}: entries differ"
        assert len(soup.select("h1")) == 1, f"{page}: expected one h1"


@pytest.mark.timeout(300)
def test_docs_rail_and_drop_down_list_the_same_pages(built_site: Path) -> None:
    """The desktop rail and the phone drop-down render from one list."""
    assert built_site.is_dir()
    for page in sorted((PUBLIC_CUPRUM / "docs").rglob("index.html")):
        soup = _soup(page)
        rail = [_attr(a, "href") for a in soup.select(".cu-docs-nav__rail a")]
        menu = [_attr(a, "href") for a in soup.select(".cu-docs-nav__panel a")]
        assert rail, f"{page}: the docs navigation is empty"
        assert rail == menu, f"{page}: the rail and the drop-down disagree"
        current = soup.select(".cu-docs-nav__rail [aria-current='page']")
        assert len(current) == 1, f"{page}: expected one current page in the rail"


@pytest.mark.timeout(300)
def test_every_guide_is_published_and_listed(built_site: Path) -> None:
    """Each guide page exists, carries tested code, and the index links it."""
    assert built_site.is_dir()
    index = _soup(PUBLIC_CUPRUM / "docs" / "guides" / "index.html")
    listed = [_attr(a, "href") for a in index.select(".cu-card__title a")]
    assert listed, "the guides index lists no guides"
    for href in listed:
        page = REPO_ROOT / "public" / href.strip("/") / "index.html"
        assert page.is_file(), f"{href} has no page"
        panels = _soup(page).select(".cu-code")
        assert panels, f"{href} carries no tested example"


#: Markers every configured route must carry, and the extra markers pages
#: under a route prefix must carry. A prefix matches the pages below it, not
#: the index page at the prefix itself.
_ROUTE_MARKERS = (
    "main",
    "h1",
    'link[rel="stylesheet"][href="/cuprum/assets/styles/cuprum.css"]',
)
_PREFIX_MARKERS = {
    "docs/guides/": (".cu-code", "figure.cu-plate"),
    "docs/api/": ("article.cu-api__entry",),
    "examples/": ("dl.cu-facts", ".cu-code"),
}


def _configured_routes() -> dict[str, Path]:
    """Map every route the Cuprum config declares to its published page."""
    config = load_site_config(REPO_ROOT / "config" / "pages.yaml")
    site = config.sites["cuprum"]
    output = REPO_ROOT / site.output_dir
    routes: dict[str, Path] = {}
    if site.homepage is not None:
        routes[site.base_path] = REPO_ROOT / site.homepage.output
    slugs = [page.output_slug for page in site.content_pages]
    slugs += [
        config.shared_content[ref].output_slug for ref in site.shared_content_refs
    ]
    for slug in slugs:
        routes[f"{site.base_path}{slug}/"] = output / slug / "index.html"
    return routes


def _required_markers(route: str) -> list[str]:
    """Return the selectors the page at ``route`` must match."""
    markers = list(_ROUTE_MARKERS)
    slug = route.removeprefix("/cuprum/")
    for prefix, extra in _PREFIX_MARKERS.items():
        if slug.startswith(prefix) and slug != prefix:
            markers.extend(extra)
    return markers


@pytest.mark.timeout(300)
def test_every_configured_route_is_published_with_its_markers(
    built_site: Path,
) -> None:
    """Each route in the config has a page carrying the markers its kind needs.

    The routes come from ``config/pages.yaml`` rather than from the built
    tree, so a page the build silently drops fails here by name, and a new
    guide, API group, or job sheet is held to its kind's markers as soon as
    it is configured.
    """
    assert built_site.is_dir()
    routes = _configured_routes()
    assert "/cuprum/" in routes, "the Cuprum home page is not configured"
    assert len(routes) >= MIN_PUBLISHED_PAGES, sorted(routes)
    for kind in _PREFIX_MARKERS:
        assert any(
            route.startswith(f"/cuprum/{kind}") and route != f"/cuprum/{kind}"
            for route in routes
        ), f"no configured route under /cuprum/{kind}"
    for route, page in routes.items():
        assert page.is_file(), f"{route} is configured but {page} was not built"
        soup = _soup(page)
        for marker in _required_markers(route):
            assert soup.select_one(marker) is not None, f"{route} lacks {marker!r}"
        assert len(soup.select("h1")) == 1, f"{route}: expected one h1"


#: A representative sample: the home page, a job sheet, a guide, and an API
#: page. The layout's scripts are chrome shared by every page, so a sample
#: catches a regression without walking the whole published tree.
_SCRIPT_SAMPLE_PAGES = (
    PUBLIC_CUPRUM / "index.html",
    PUBLIC_CUPRUM / "examples" / "deployment-helper" / "index.html",
    PUBLIC_CUPRUM / "docs" / "guides" / "run-a-command" / "index.html",
    PUBLIC_CUPRUM / "docs" / "api" / "commands" / "index.html",
)
_EXPECTED_SCRIPTS = (
    "/cuprum/assets/js/copy-code.js",
    "/cuprum/assets/js/routemap.js",
)


@pytest.mark.timeout(300)
def test_pages_load_the_copy_code_and_routemap_scripts(built_site: Path) -> None:
    """Every page carries the two deferred chrome scripts, in order."""
    assert built_site.is_dir()
    for page in _SCRIPT_SAMPLE_PAGES:
        assert page.is_file(), page
        scripts = _soup(page).select("script[src]")
        sources = [
            _attr(script, "src")
            for script in scripts
            if _attr(script, "src") in _EXPECTED_SCRIPTS
        ]
        assert sources == list(_EXPECTED_SCRIPTS), f"{page}: {sources}"
        for src in _EXPECTED_SCRIPTS:
            script = next(s for s in scripts if _attr(s, "src") == src)
            assert script.has_attr("defer"), f"{page}: {src} is not deferred"


#: Call sites in the guides that exercise each shape `api.ref` resolves: a
#: plain export, a dotted member, and a dotted module entry with a label.
_API_REF_CALL_SITES = (
    ("docs/guides/run-a-command", "SafeCmd"),
    ("docs/guides/output", "SafeCmd.lines"),
    ("docs/guides/migrate", "cuprum.sinks"),
)


def _expected_ref_href(name: str) -> str:
    """Return the href `api.ref(name)` should produce, from the generated data."""
    head, _, member = name.partition(".")
    for group in _api_groups():
        entries = typ.cast("list[dict[str, object]]", group["entries"])
        for e in entries:
            members = typ.cast("list[dict[str, object]]", e.get("members") or [])
            member_names = [m["name"] for m in members]
            is_member = e["name"] == head and bool(member) and member in member_names
            if e["name"] == name or is_member:
                return f"/cuprum/docs/api/{group['slug']}/#{name}"
    message = f"no generated API entry matches {name!r}"
    raise AssertionError(message)


@pytest.mark.parametrize(("slug", "name"), _API_REF_CALL_SITES)
@pytest.mark.timeout(300)
def test_api_ref_links_to_the_named_entry(
    built_site: Path, slug: str, name: str
) -> None:
    """A reference from a guide points at a real anchor on the right group page."""
    assert built_site.is_dir()
    page = PUBLIC_CUPRUM / slug / "index.html"
    assert page.is_file(), page
    expected_href = _expected_ref_href(name)
    anchors = [
        a for a in _soup(page).select("a[href]") if _attr(a, "href") == expected_href
    ]
    assert anchors, f"{page}: no link to {expected_href!r}"

    target_path, _, anchor_id = expected_href.partition("#")
    target_page = REPO_ROOT / "public" / target_path.strip("/") / "index.html"
    assert target_page.is_file(), target_page
    assert _soup(target_page).find(id=anchor_id) is not None, (
        f"{target_page}: no element with id {anchor_id!r}"
    )


def _api_jinja_environment() -> Environment:
    """Return a Jinja environment configured like `ContentPageGenerator`'s.

    Loading from `templates/cuprum` lets `_api.jinja` resolve its own
    `_icons.jinja` and `data/api.jinja` imports; `api.ref` needs no other
    template variables to build a link or to fail on a missing one.
    """
    return template_environment(CUPRUM_TEMPLATES)


@pytest.mark.parametrize(
    "name",
    ["NoSuchName", "SafeCmd.no_such_member"],
    ids=["unknown-export", "unknown-member"],
)
def test_api_ref_fails_the_build_for_an_unknown_reference(name: str) -> None:
    """`api.ref` calls the deliberately undefined `raise_missing_reference`.

    Nothing defines that global, so referencing a name or member the
    generated data does not have raises `TemplateError`, which is how a
    stale reference fails the build today rather than publishing quietly.
    """
    env = _api_jinja_environment()
    with pytest.raises(TemplateError, match="undefined is not callable"):
        env.render_str(f"{{% import '_api.jinja' as api %}}{{{{ api.ref({name!r}) }}}}")
