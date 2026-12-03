"""The orchestration behind ``pages generate``.

:mod:`df12_pages.cli` parses the command line into a :class:`GenerateRequest`
and hands it here. This module decides which sites and pages to render, runs
the documentation bundles through a bounded worker pool, publishes them in
configuration order, and writes each site's index, homepage, about page,
shared content, content pages, and static assets.

Every written path is printed to stdout as ``wrote <path>``, prefixed with
``[<site>]`` for a sub-site, so a build's output can be read by machine;
progress and timing records go to this module's logger.
"""

from __future__ import annotations

import dataclasses as dc
import logging
import shutil
import time
import typing as typ
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from pathlib import Path

from cyclopts import Parameter

from .about_page import AboutPageBuilder
from .config import SharedContentPageChrome, SiteConfig
from .content_page import ContentPageGenerator
from .docs_index import DocsIndexBuilder
from .generator import PageContentGenerator
from .generator.page_generator import publish_document
from .homepage import HomePageBuilder
from .shared_content import SharedContentGenerator
from .subsite_homepage import SubSiteHomePageBuilder

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .config import PageConfig, SubSiteConfig
    from .generator.page_generator import RenderedDocument

DEFAULT_DOC_WORKERS = 8

_log = logging.getLogger(__name__)


class PagesUsageError(ValueError):
    """A command-line argument combination the generator cannot honour."""


@Parameter(name="*")
@dc.dataclass(frozen=True, slots=True)
class GenerateRequest:
    """What ``pages generate`` was asked to render.

    The fields are flattened into the command's own flags, so ``--page``,
    ``--site``, and the rest keep their names.
    """

    page: typ.Annotated[
        str | None, Parameter(help="Page identifier", env_var="INPUT_PAGE")
    ] = None
    source_url: typ.Annotated[
        str | None,
        Parameter(help="Override the page source URL", env_var="INPUT_SOURCE_URL"),
    ] = None
    output_dir: typ.Annotated[
        Path | None,
        Parameter(help="Override the output folder", env_var="INPUT_OUTPUT_DIR"),
    ] = None
    site: typ.Annotated[
        str | None, Parameter(help="Generate a specific sub-site only")
    ] = None
    doc_workers: typ.Annotated[
        int, Parameter(help="Concurrent documentation bundles")
    ] = DEFAULT_DOC_WORKERS
    all_sites: typ.Annotated[
        bool, Parameter(help="Generate main site and all sub-sites")
    ] = False

    @property
    def overrides_output(self) -> bool:
        """Whether a single bundle's source URL or output folder is overridden."""
        return self.source_url is not None or self.output_dir is not None

    @property
    def renders_partially(self) -> bool:
        """Whether the request narrows the render to part of a site."""
        return self.page is not None or self.overrides_output

    def validate(self) -> None:
        """Reject a combination of options the generator cannot honour.

        Raises
        ------
        PagesUsageError
            If ``--doc-workers`` is less than one; if ``--site`` and
            ``--all-sites`` are both supplied; if ``--source-url`` or
            ``--output-dir`` is combined with ``--site``; or if ``--all-sites``
            is combined with ``--page``, ``--source-url``, or ``--output-dir``.
        """
        rules = (
            (self.doc_workers < 1, "--doc-workers must be at least one"),
            (
                bool(self.site) and self.all_sites,
                "--site and --all-sites are mutually exclusive",
            ),
            (
                bool(self.site) and self.overrides_output,
                "--source-url and --output-dir are not supported with --site",
            ),
            (
                self.all_sites and self.renders_partially,
                (
                    "--all-sites does not support partial render overrides"
                    " (--page, --source-url, --output-dir)"
                ),
            ),
        )
        for broken, message in rules:
            if broken:
                raise PagesUsageError(message)


@dc.dataclass(frozen=True, slots=True)
class BuildSettings:
    """How every documentation bundle in one run is rendered.

    Attributes
    ----------
    doc_workers : int
        Maximum number of bundles rendered concurrently.
    github_token : str or None
        Token each bundle uses for its commit-date lookup.
    """

    doc_workers: int = DEFAULT_DOC_WORKERS
    github_token: str | None = None


@dc.dataclass(frozen=True, slots=True)
class DocumentOverrides:
    """Per-run settings passed to every documentation bundle's generator.

    Attributes
    ----------
    templates_dir : Path or None
        Template root for sub-site bundles.
    source_url : str or None
        Source URL override; only valid for a single bundle.
    output_dir : Path or None
        Output directory override; only valid for a single bundle.
    github_token : str or None
        Token passed to each generator for its commit-date lookup.
    """

    templates_dir: Path | None = None
    source_url: str | None = None
    output_dir: Path | None = None
    github_token: str | None = None


def _format_path(path: Path) -> str:
    """Return a cwd-relative path when possible, otherwise the absolute path."""
    if path.is_absolute():
        try:
            return str(path.relative_to(Path.cwd()))
        except ValueError:  # pragma: no cover - fallback for different roots
            return str(path)
    return str(path)


def _report(path: Path, prefix: str = "") -> None:
    """Print one written path in the machine-readable ``wrote`` form."""
    print(f"{prefix}wrote {_format_path(path)}")


def _rendered_in_batches(
    pages: list[PageConfig],
    workers: int,
    render: cabc.Callable[[PageConfig], RenderedDocument],
) -> cabc.Iterator[RenderedDocument]:
    """Render bundles, serially or one worker-sized batch at a time, in order."""
    if workers == 1 or len(pages) <= 1:
        yield from map(render, pages)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for batch in batched(pages, min(workers, len(pages)), strict=False):
            yield from pool.map(render, batch)


def _publish_documents(
    pages: list[PageConfig],
    workers: int,
    render: cabc.Callable[[PageConfig], RenderedDocument],
) -> cabc.Iterator[Path]:
    """Render bundles and publish potentially overlapping paths in order.

    Scheduling and publication live here and nowhere else: ``render`` is the
    caller's command, so this unit makes no network request of its own. At
    most one worker-sized batch of rendered HTML is held in memory, and each
    batch publishes in configuration order whatever order its renders finish.

    Parameters
    ----------
    pages : list[PageConfig]
        Bundles in configuration order.
    workers : int
        Maximum concurrency; one bundle is published at a time regardless.
    render : callable
        Produces one bundle's :class:`RenderedDocument`; called from the pool.

    Yields
    ------
    Path
        Written HTML paths, in configuration order.
    """
    for document in _rendered_in_batches(pages, workers, render):
        yield from publish_document(document)


def _write_documents(
    pages: list[PageConfig],
    workers: int,
    overrides: DocumentOverrides | None = None,
) -> cabc.Iterator[Path]:
    """Time and log a publication run, yielding its paths in configuration order.

    Parameters
    ----------
    pages : list[PageConfig]
        Bundles in configuration order.
    workers : int
        Configured concurrency limit; the effective count is the smaller of it
        and the bundle count.
    overrides : DocumentOverrides or None, optional
        Template root, single-bundle overrides, and token for each generator.

    Yields
    ------
    Path
        Written HTML paths, in configuration order.
    """
    settings = overrides or DocumentOverrides()
    started = time.perf_counter()
    # The pool never runs more bundles at once than there are bundles to run.
    effective_workers = min(workers, len(pages))
    _log.info(
        "rendering %d document bundle(s) with %d effective worker(s) (limit %d)",
        len(pages),
        effective_workers,
        workers,
    )

    def render(page: PageConfig) -> RenderedDocument:
        """Keep each generator and its render state local to one job."""
        bundle_started = time.perf_counter()
        try:
            document = PageContentGenerator(
                page,
                templates_dir=settings.templates_dir,
                source_url=settings.source_url,
                output_dir=settings.output_dir,
                github_token=settings.github_token,
            ).render()
        except Exception:
            _log.exception("document bundle %r failed to render", page.key)
            raise
        _log.info(
            "rendered document bundle %r in %.3f s",
            page.key,
            time.perf_counter() - bundle_started,
        )
        return document

    yield from _publish_documents(pages, workers, render)
    _log.info(
        "wrote %d document bundle(s) in %.3f s",
        len(pages),
        time.perf_counter() - started,
    )


def _main_site_pages(site_config: SiteConfig, page: str | None) -> list[PageConfig]:
    """Return the main-site bundles a run renders: one named page, or all."""
    if page:
        return [site_config.get_page(page)]
    return list(site_config.pages.values())


def _shared_output_root(site_config: SiteConfig) -> Path:
    """Return where the main site's shared content is written."""
    if site_config.docs_index_output is not None:
        return site_config.docs_index_output.parent
    return Path("public")


def _write_main_site_pages(site_config: SiteConfig) -> None:
    """Write the main site's docs index, homepage, about page, and shared content."""
    _report(DocsIndexBuilder(site_config).run())
    if site_config.homepage:
        _report(HomePageBuilder(site_config.homepage).run())
    if site_config.about:
        _report(AboutPageBuilder(site_config.about).run())
    output_root = _shared_output_root(site_config)
    for shared in site_config.shared_content.values():
        _report(SharedContentGenerator(shared, output_root).run())


def _reject_overrides_for_several_pages(
    target_pages: list[PageConfig], request: GenerateRequest
) -> None:
    """Refuse a source URL or output folder override that would meet several pages.

    Raises
    ------
    ValueError
        If either override is set and more than one page is being rendered.
    """
    overridden = bool(request.source_url or request.output_dir)
    if overridden and len(target_pages) > 1:
        msg = "Cannot override source_url/output_dir when generating multiple pages."
        raise ValueError(msg)


def _generate_main_site(
    site_config: SiteConfig, request: GenerateRequest, settings: BuildSettings
) -> None:
    """Generate the main df12 site pages.

    Raises
    ------
    ValueError
        If a source URL or output directory override is given for more than
        one page.
    """
    target_pages = _main_site_pages(site_config, request.page)
    _reject_overrides_for_several_pages(target_pages, request)
    overrides = DocumentOverrides(
        source_url=request.source_url,
        output_dir=request.output_dir,
        github_token=settings.github_token,
    )
    for path in _write_documents(
        target_pages, settings.doc_workers, overrides=overrides
    ):
        _report(path)
    if not request.page:
        _write_main_site_pages(site_config)


def _copy_static_assets(subsite: SubSiteConfig) -> None:
    """Copy ``subsite`` static assets to its output directory.

    Parameters
    ----------
    subsite : SubSiteConfig
        Sub-site configuration whose ``static_assets_dir`` will be copied.

    Raises
    ------
    ValueError
        If ``static_assets_dir`` is configured but does not exist or is not
        a directory.
    """
    if not subsite.static_assets_dir:
        return
    if not subsite.static_assets_dir.is_dir():
        msg = (
            f"Sub-site '{subsite.key}' static_assets_dir does not exist "
            f"or is not a directory: {subsite.static_assets_dir}"
        )
        raise ValueError(msg)
    dest = subsite.output_dir / "assets"
    shutil.copytree(subsite.static_assets_dir, dest, dirs_exist_ok=True)
    print(f"[{subsite.key}] copied static assets to {_format_path(dest)}")


def _subsite_pages(subsite: SubSiteConfig, page: str | None) -> list[PageConfig]:
    """Return the sub-site bundles a run renders: one named page, or all.

    Raises
    ------
    ValueError
        If *page* is given but names no page of *subsite*.
    """
    if not page:
        return list(subsite.pages.values())
    if page not in subsite.pages:
        available = ", ".join(sorted(subsite.pages))
        msg = f"Unknown page '{page}' in site '{subsite.key}'. Known: {available}"
        raise ValueError(msg)
    return [subsite.pages[page]]


def _subsite_prefix(subsite: SubSiteConfig) -> str:
    """Return the ``[site]`` prefix of a sub-site's ``wrote`` lines."""
    return f"[{subsite.key}] "


def _write_subsite_docs_index(subsite: SubSiteConfig) -> None:
    """Write a sub-site's docs index, when it has pages and an index output."""
    if not (subsite.pages and subsite.docs_index_output):
        return
    scoped = SiteConfig(
        pages=subsite.pages,
        docs_index_output=subsite.docs_index_output,
        theme=subsite.theme,
    )
    path = DocsIndexBuilder(scoped, templates_dir=subsite.templates_dir).run()
    _report(path, _subsite_prefix(subsite))


def _write_subsite_homepage(subsite: SubSiteConfig) -> None:
    """Write a sub-site's homepage, when it configures one."""
    if not subsite.homepage:
        return
    path = SubSiteHomePageBuilder(
        subsite.homepage,
        templates_dir=subsite.templates_dir,
        nav_links=subsite.nav_links,
        parent_link=subsite.parent_link,
        base_path=subsite.base_path,
        template_vars=subsite.template_vars,
    ).run()
    _report(path, _subsite_prefix(subsite))


def _write_subsite_about(subsite: SubSiteConfig) -> None:
    """Write a sub-site's about page, when it configures one."""
    if not subsite.about:
        return
    path = AboutPageBuilder(subsite.about, templates_dir=subsite.templates_dir).run()
    _report(path, _subsite_prefix(subsite))


def _subsite_chrome(subsite: SubSiteConfig) -> SharedContentPageChrome:
    """Return the navigation and branding shared content wears on a sub-site."""
    return SharedContentPageChrome(
        nav_links=subsite.nav_links,
        parent_link=subsite.parent_link,
        stylesheet=subsite.stylesheet,
        site_title_suffix=subsite.theme.site_name,
        site_brand=subsite.theme.site_name,
        template_vars=subsite.template_vars,
    )


def _write_subsite_shared_content(
    site_config: SiteConfig, subsite: SubSiteConfig
) -> None:
    """Write the shared pages a sub-site opts into, in its own chrome.

    Raises
    ------
    ValueError
        If the sub-site references shared content the site does not define.
    """
    for ref_key in subsite.shared_content_refs:
        shared = site_config.shared_content.get(ref_key)
        if not shared:
            msg = (
                f"Sub-site '{subsite.key}' references "
                f"unknown shared content '{ref_key}'."
            )
            raise ValueError(msg)
        path = SharedContentGenerator(
            shared,
            subsite.output_dir,
            templates_dir=subsite.templates_dir,
            page_chrome=_subsite_chrome(subsite),
        ).run()
        _report(path, _subsite_prefix(subsite))


def _write_subsite_content_pages(subsite: SubSiteConfig) -> None:
    """Write a sub-site's content pages."""
    for page_config in subsite.content_pages:
        path = ContentPageGenerator(
            page_config,
            subsite.output_dir,
            templates_dir=subsite.templates_dir,
            nav_links=subsite.nav_links,
            stylesheet=subsite.stylesheet,
            parent_link=subsite.parent_link,
            base_path=subsite.base_path,
            template_vars=subsite.template_vars,
        ).run()
        _report(path, _subsite_prefix(subsite))


def _generate_subsite(
    site_config: SiteConfig,
    subsite: SubSiteConfig,
    settings: BuildSettings | None = None,
    *,
    page: str | None = None,
) -> None:
    """Generate all pages for a single sub-site.

    Parameters
    ----------
    site_config : SiteConfig
        Top-level site configuration, used to resolve shared content.
    subsite : SubSiteConfig
        Configuration for the sub-site to generate.
    settings : BuildSettings or None, optional
        Worker count and token for the documentation bundles; defaults to
        eight workers and no token.
    page : str or None, optional
        Specific page key to render; when ``None`` (default) all pages,
        the docs index, homepage, about page, shared content, content
        pages, and static assets are rendered.

    Raises
    ------
    ValueError
        If ``page`` is supplied but does not name a known page in
        ``subsite.pages``.  If a ``shared_content_refs`` entry does not
        resolve to a known shared-content block.  If
        ``static_assets_dir`` is configured but does not exist or is not
        a directory.
    """
    build = settings or BuildSettings()
    overrides = DocumentOverrides(
        templates_dir=subsite.templates_dir, github_token=build.github_token
    )
    target_pages = _subsite_pages(subsite, page)
    for path in _write_documents(target_pages, build.doc_workers, overrides=overrides):
        _report(path, _subsite_prefix(subsite))
    if page is not None:
        return
    _write_subsite_docs_index(subsite)
    _write_subsite_homepage(subsite)
    _write_subsite_about(subsite)
    _write_subsite_shared_content(site_config, subsite)
    _write_subsite_content_pages(subsite)
    _copy_static_assets(subsite)


def _named_subsite(site_config: SiteConfig, key: str) -> SubSiteConfig:
    """Return the sub-site called *key*.

    Raises
    ------
    PagesUsageError
        If no sub-site has that key.
    """
    if key not in site_config.sites:
        available = ", ".join(sorted(site_config.sites))
        msg = f"Unknown site '{key}'. Known sites: {available}"
        raise PagesUsageError(msg)
    return site_config.sites[key]


def build_sites(
    site_config: SiteConfig, request: GenerateRequest, github_token: str | None
) -> None:
    """Generate the sites and pages a validated request asks for.

    One sub-site when the request names one; otherwise the main site, and
    every sub-site too when the request asks for all of them. The whole run
    is timed and logged once.

    Parameters
    ----------
    site_config : SiteConfig
        The loaded ``pages.yaml``.
    request : GenerateRequest
        The validated command-line request.
    github_token : str or None
        Token each documentation bundle uses for its commit-date lookup.

    Raises
    ------
    PagesUsageError
        If the request names an unknown sub-site.
    ValueError
        If a named page, shared-content reference, or static-assets folder
        does not exist, or single-bundle overrides meet several pages.
    """
    # One total per invocation, so a whole `--all-sites` run can be timed from
    # the outside as well as from the per-site worker loop.
    started = time.perf_counter()
    settings = BuildSettings(request.doc_workers, github_token)
    if request.site:
        subsite = _named_subsite(site_config, request.site)
        _generate_subsite(site_config, subsite, settings, page=request.page)
        _log.info(
            "generated site %r in %.3f s", request.site, time.perf_counter() - started
        )
        return
    _generate_main_site(site_config, request, settings)
    if request.all_sites:
        for subsite in site_config.sites.values():
            _generate_subsite(site_config, subsite, settings)
    _log.info("generated the requested sites in %.3f s", time.perf_counter() - started)


__all__ = [
    "DEFAULT_DOC_WORKERS",
    "BuildSettings",
    "DocumentOverrides",
    "GenerateRequest",
    "PagesUsageError",
    "build_sites",
]
