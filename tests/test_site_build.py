"""Tests of the build request, its routing, and the ``pages generate`` surface.

:mod:`df12_pages.site_build` owns what a build renders; :mod:`df12_pages.cli`
owns how ``pages generate`` spells the request. These tests hold each usage
rule to its message, the router to the sites it names, the error paths to the
error they raise, and the command line to the flags and ``INPUT_*`` variables
it has always taken.
"""

from __future__ import annotations

import dataclasses as dc
import subprocess
import sys
import typing as typ
from pathlib import Path
from types import SimpleNamespace

import pytest

from df12_pages import cli, site_build
from df12_pages.cli import GenerateOptions
from df12_pages.config import SharedContentConfig, SiteConfig
from df12_pages.releases import ReleaseInfo
from df12_pages.site_build import BuildSettings, GenerateRequest, PagesUsageError

if typ.TYPE_CHECKING:
    from pytest_mock import MockerFixture

    from df12_pages.config import SubSiteConfig

REPO_CONFIG = Path(__file__).resolve().parents[1] / "config" / "pages.yaml"

_SITE_WITH_OVERRIDE = "--source-url and --output-dir are not supported with --site"
_ALL_SITES_PARTIAL = (
    "--all-sites does not support partial render overrides"
    " (--page, --source-url, --output-dir)"
)


def _site_config(**fields: object) -> SiteConfig:
    """Return a stand-in site configuration carrying only *fields*."""
    return typ.cast("SiteConfig", SimpleNamespace(**fields))


# -- the request's usage rules ------------------------------------------------


@pytest.mark.parametrize(
    ("build_request", "message"),
    [
        (GenerateRequest(doc_workers=0), "--doc-workers must be at least one"),
        (
            GenerateRequest(site="mxd", all_sites=True),
            "--site and --all-sites are mutually exclusive",
        ),
        (GenerateRequest(site="mxd", source_url="https://x"), _SITE_WITH_OVERRIDE),
        (GenerateRequest(site="mxd", output_dir=Path("out")), _SITE_WITH_OVERRIDE),
        (GenerateRequest(all_sites=True, page="intro"), _ALL_SITES_PARTIAL),
        (GenerateRequest(all_sites=True, source_url="https://x"), _ALL_SITES_PARTIAL),
        (GenerateRequest(all_sites=True, output_dir=Path("out")), _ALL_SITES_PARTIAL),
    ],
    ids=[
        "no-workers",
        "site-and-all-sites",
        "site-with-source-url",
        "site-with-output-dir",
        "all-sites-with-page",
        "all-sites-with-source-url",
        "all-sites-with-output-dir",
    ],
)
def test_validate_rejects_each_unsupported_combination(
    build_request: GenerateRequest, message: str
) -> None:
    """Test that each usage rule refuses its combination with its own message."""
    with pytest.raises(PagesUsageError) as excinfo:
        build_request.validate()

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    "build_request",
    [
        GenerateRequest(),
        GenerateRequest(page="intro", source_url="https://x", output_dir=Path("o")),
        GenerateRequest(site="mxd", page="intro"),
        GenerateRequest(all_sites=True, doc_workers=1),
    ],
    ids=["defaults", "one-page-overridden", "one-subsite-page", "all-sites"],
)
def test_validate_accepts_a_supported_request(build_request: GenerateRequest) -> None:
    """Test that a request the generator can honour passes untouched."""
    build_request.validate()


# -- routing and error paths --------------------------------------------------


def test_build_sites_rejects_an_unknown_site() -> None:
    """Test that a sub-site name the config lacks is a usage error naming the rest."""
    site_config = _site_config(sites={"netsuke": object(), "mxd": object()})

    with pytest.raises(PagesUsageError) as excinfo:
        site_build.build_sites(site_config, GenerateRequest(site="nope"), None)

    assert str(excinfo.value) == "Unknown site 'nope'. Known sites: mxd, netsuke"


def test_build_sites_renders_the_main_site_then_every_subsite(
    mocker: MockerFixture,
) -> None:
    """Test that --all-sites renders the main site first, then each sub-site."""
    rendered: list[tuple[str, BuildSettings]] = []
    mocker.patch.object(
        site_build,
        "_generate_main_site",
        side_effect=lambda _config, _request, settings: rendered.append(
            ("main", settings)
        ),
    )
    mocker.patch.object(
        site_build,
        "_generate_subsite",
        side_effect=lambda _config, subsite, settings: rendered.append(
            (subsite.key, settings)
        ),
    )
    subsites = {key: SimpleNamespace(key=key) for key in ("mxd", "netsuke")}

    site_build.build_sites(
        _site_config(sites=subsites),
        GenerateRequest(all_sites=True, doc_workers=2),
        "token",
    )

    settings = BuildSettings(doc_workers=2, github_token="token")
    assert rendered == [
        ("main", settings),
        ("mxd", settings),
        ("netsuke", settings),
    ], "every site must render, main first, with the run's settings"


@pytest.mark.parametrize(
    "build_request",
    [GenerateRequest(source_url="https://x"), GenerateRequest(output_dir=Path("o"))],
    ids=["source-url", "output-dir"],
)
def test_an_override_meeting_several_pages_is_refused(
    build_request: GenerateRequest,
) -> None:
    """Test that a single-bundle override cannot be spread over a whole site."""
    site_config = _site_config(pages={"a": object(), "b": object()}, sites={})

    with pytest.raises(ValueError, match="generating multiple pages") as excinfo:
        site_build.build_sites(site_config, build_request, None)

    assert str(excinfo.value) == (
        "Cannot override source_url/output_dir when generating multiple pages."
    )


@pytest.mark.parametrize("kind", ["missing", "file"])
def test_a_static_assets_path_that_is_not_a_folder_is_refused(
    tmp_path: Path, kind: str
) -> None:
    """Test that a sub-site's static assets must be a folder that exists."""
    assets = tmp_path / "assets-src"
    if kind == "file":
        assets.write_text("not a folder", encoding="utf-8")
    subsite = typ.cast(
        "SubSiteConfig",
        SimpleNamespace(key="mxd", static_assets_dir=assets, output_dir=tmp_path),
    )

    with pytest.raises(ValueError, match="static_assets_dir") as excinfo:
        site_build._copy_static_assets(subsite)

    assert str(excinfo.value) == (
        "Sub-site 'mxd' static_assets_dir does not exist or is not a directory: "
        f"{assets}"
    )


# -- page-scoped runs ---------------------------------------------------------

_SUBSITE_WRITERS = (
    "_write_subsite_docs_index",
    "_write_subsite_homepage",
    "_write_subsite_about",
    "_write_subsite_shared_content",
    "_write_subsite_content_pages",
    "_copy_static_assets",
)


@dc.dataclass
class _BuildRecord:
    """What a run handed to the document writer and which full-run writers ran."""

    bundles: list[str] = dc.field(default_factory=list)
    writers: list[str] = dc.field(default_factory=list)


@pytest.fixture
def build_record(mocker: MockerFixture) -> _BuildRecord:
    """Record the bundles and site-wide writers a build reaches, writing nothing."""
    record = _BuildRecord()

    def write_documents(
        pages: list[SimpleNamespace], _workers: int, **_kwargs: object
    ) -> list[Path]:
        """Record each bundle's key and report no files written."""
        record.bundles.extend(page.key for page in pages)
        return []

    mocker.patch.object(site_build, "_write_documents", side_effect=write_documents)
    for name in ("_write_main_site_pages", *_SUBSITE_WRITERS):
        mocker.patch.object(
            site_build,
            name,
            side_effect=lambda *_args, name=name: record.writers.append(name),
        )
    return record


def _pages(*keys: str) -> dict[str, SimpleNamespace]:
    """Return stand-in page configs keyed, and identified, by *keys*."""
    return {key: SimpleNamespace(key=key) for key in keys}


def _main_site(*keys: str) -> SiteConfig:
    """Return a main-site config whose pages are *keys*, and no sub-sites."""
    pages = _pages(*keys)
    return _site_config(pages=pages, sites={}, get_page=pages.__getitem__)


def _one_subsite(*keys: str) -> SiteConfig:
    """Return a config holding one sub-site, ``mxd``, whose pages are *keys*."""
    subsite = SimpleNamespace(
        key="mxd", pages=_pages(*keys), templates_dir=Path("templates/mxd")
    )
    return _site_config(sites={"mxd": subsite})


@pytest.mark.parametrize(
    ("page", "bundles", "writers"),
    [
        ("intro", ["intro"], []),
        (None, ["intro", "guide"], ["_write_main_site_pages"]),
    ],
    ids=["named-page", "whole-site"],
)
def test_the_main_site_renders_only_what_the_request_names(
    build_record: _BuildRecord,
    page: str | None,
    bundles: list[str],
    writers: list[str],
) -> None:
    """Test that a named page renders that bundle alone, and skips the site pages."""
    site_build.build_sites(
        _main_site("intro", "guide"), GenerateRequest(page=page), None
    )

    assert build_record.bundles == bundles
    assert build_record.writers == writers


@pytest.mark.parametrize(
    ("page", "bundles", "writers"),
    [
        ("guide", ["guide"], []),
        (None, ["intro", "guide"], list(_SUBSITE_WRITERS)),
    ],
    ids=["named-page", "whole-subsite"],
)
def test_a_subsite_renders_only_what_the_request_names(
    build_record: _BuildRecord,
    page: str | None,
    bundles: list[str],
    writers: list[str],
) -> None:
    """Test that a named sub-site page renders that bundle and no site-wide page."""
    site_build.build_sites(
        _one_subsite("intro", "guide"), GenerateRequest(site="mxd", page=page), None
    )

    assert build_record.bundles == bundles
    assert build_record.writers == writers


def test_an_unknown_subsite_page_is_refused_before_anything_renders(
    build_record: _BuildRecord,
) -> None:
    """Test that a page the sub-site lacks is an error naming the pages it has."""
    with pytest.raises(ValueError, match="Unknown page") as excinfo:
        site_build.build_sites(
            _one_subsite("intro", "guide"),
            GenerateRequest(site="mxd", page="nope"),
            None,
        )

    assert str(excinfo.value) == (
        "Unknown page 'nope' in site 'mxd'. Known: guide, intro"
    )
    assert build_record == _BuildRecord(), "nothing may render"


def test_an_unknown_shared_content_reference_is_refused() -> None:
    """Test that a sub-site opting into undefined shared content is an error."""
    subsite = typ.cast(
        "SubSiteConfig", SimpleNamespace(key="mxd", shared_content_refs=["imprint"])
    )

    with pytest.raises(ValueError, match="unknown shared content") as excinfo:
        site_build._write_subsite_shared_content(
            _site_config(shared_content={}), subsite
        )

    assert str(excinfo.value) == (
        "Sub-site 'mxd' references unknown shared content 'imprint'."
    )


# -- the command line ---------------------------------------------------------


def test_options_mirror_the_request_field_for_field() -> None:
    """Test that the CLI options and the build request cannot drift apart."""
    options = [(f.name, f.default) for f in dc.fields(GenerateOptions)]
    request = [(f.name, f.default) for f in dc.fields(GenerateRequest)]

    assert options == request, "each flag must be a request field, default and all"


def test_options_hand_every_value_to_the_request() -> None:
    """Test that converting the options carries each value across unchanged."""
    options = GenerateOptions(
        page="intro",
        source_url="https://x",
        output_dir=Path("o"),
        site="mxd",
        doc_workers=3,
        all_sites=True,
    )

    assert options.to_request() == GenerateRequest(
        page="intro",
        source_url="https://x",
        output_dir=Path("o"),
        site="mxd",
        doc_workers=3,
        all_sites=True,
    )


def test_generate_help_lists_every_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """Test that `pages generate --help` still offers all seven flags."""
    with pytest.raises(SystemExit):
        cli.app(["generate", "--help"])

    out = capsys.readouterr().out
    for flag in (
        "--config",
        "--page",
        "--source-url",
        "--output-dir",
        "--site",
        "--doc-workers",
        "--all-sites",
    ):
        assert flag in out, f"{flag} must stay on the command line"


@pytest.mark.parametrize(
    ("field", "setting"),
    [
        ("page", ("intro", "intro")),
        ("source_url", ("https://x", "https://x")),
        ("output_dir", ("out", Path("out"))),
        ("site", ("mxd", "mxd")),
        ("doc_workers", ("3", 3)),
    ],
)
def test_input_variables_reach_the_request(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    field: str,
    setting: tuple[str, object],
) -> None:
    """Test that each INPUT_* variable a CI step sets reaches the build request."""
    raw, expected = setting
    monkeypatch.setenv(f"INPUT_{field.upper()}", raw)
    mocker.patch.object(cli, "load_site_config", return_value=_site_config())
    build = mocker.patch.object(cli, "build_sites")

    with pytest.raises(SystemExit) as excinfo:
        cli.app(["generate"])

    assert excinfo.value.code == 0
    assert getattr(build.call_args.args[1], field) == expected


# Cyclopts warns whenever it is called without explicit tokens under pytest;
# ``main`` deliberately parses ``sys.argv`` and has no tokens to pass.
@pytest.mark.filterwarnings(
    "ignore:Cyclopts application invoked without tokens:UserWarning"
)
@pytest.mark.parametrize(
    ("argv", "error"),
    [
        (
            ["--site", "mxd", "--all-sites"],
            "error: --site and --all-sites are mutually exclusive",
        ),
        (["--site", "nope"], "error: Unknown site 'nope'. Known sites: "),
    ],
    ids=["conflicting-flags", "unknown-site"],
)
def test_pages_generate_reports_a_usage_error_in_one_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    error: str,
) -> None:
    """Test that the entry point exits 1 with a single error line, no traceback."""
    monkeypatch.setattr(
        sys, "argv", ["pages", "generate", "--config", str(REPO_CONFIG), *argv]
    )

    with pytest.raises(SystemExit) as excinfo:
        cli.main()

    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith(error), err
    assert err.count("\n") == 1, "stderr must be exactly one line"


@pytest.mark.parametrize(("returncode", "status"), [(3, 3), (0, 1)])
def test_a_failed_command_keeps_its_status_but_never_reports_success(
    capsys: pytest.CaptureFixture[str], returncode: int, status: int
) -> None:
    """Test that a reported subprocess failure exits non-zero, even from status 0."""
    exc = subprocess.CalledProcessError(returncode, ["tofu", "plan"])

    assert cli._report_failure(exc) == status
    assert capsys.readouterr().err.startswith("error: tofu")


# -- bump's report ------------------------------------------------------------


@pytest.mark.parametrize(
    ("release", "label"),
    [
        (None, "no releases found"),
        (
            ReleaseInfo(tag_name="v1.2.0", published_at="2026-11-01"),
            "v1.2.0 (2026-11-01)",
        ),
        (ReleaseInfo(tag_name="v1.2.0"), "v1.2.0"),
    ],
    ids=["none", "published", "undated"],
)
def test_release_label_describes_what_bump_recorded(
    release: ReleaseInfo | None, label: str
) -> None:
    """Test that each recorded release is reported as `pages bump` prints it."""
    assert cli._release_label(release) == label


def test_shared_content_is_written_to_the_site_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The docs hub's own directory must not capture the legal pages."""
    roots: list[Path] = []

    class RecordingGenerator:
        """Record the output root and render nothing."""

        def __init__(self, _shared: object, output_root: Path) -> None:
            """Keep the root this page would be written beneath."""
            roots.append(output_root)

        def run(self) -> Path:
            """Return a path without writing it."""
            return roots[-1]

    monkeypatch.setattr(site_build, "SharedContentGenerator", RecordingGenerator)
    shared = SharedContentConfig(
        key="terms", label="Terms", source="terms.md", output_slug="terms-of-use"
    )
    site_config = SiteConfig(
        pages={},
        docs_index_output=tmp_path / "docs" / "index.html",
        output_dir=tmp_path,
        shared_content={"terms": shared},
    )

    site_build._write_main_site_pages(site_config)

    assert roots == [tmp_path]
    assert (tmp_path / "docs" / "index.html").is_file()
