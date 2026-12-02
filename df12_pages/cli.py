"""Cyclopts CLI entrypoint for generating df12 documentation and metadata artifacts.

The ``pages`` console script defined here can render static HTML from Markdown,
rebuild the docs index and homepage, and update release metadata in
``pages.yaml`` by talking to the GitHub API. Typical usage involves running
``pages generate`` locally or in CI to regenerate docs, and ``pages bump`` to
persist the latest GitHub releases so the docs can reference the current
version tag.

``pages generate`` parses its flags and ``INPUT_*`` environment variables into
a :class:`GenerateOptions` object and converts it to a
:class:`~df12_pages.site_build.GenerateRequest`. The request is passed to
:func:`df12_pages.site_build.build_sites`, which performs the site generation.
This module keeps argument parsing, the free-threaded CPython check, and the
reporting of expected failures.

Examples
--------
Generate all pages for the default configuration:

>>> from df12_pages.cli import main
>>> main()  # doctest: +SKIP

Regenerate a single page into a custom directory:

>>> from df12_pages.cli import app
>>> app.run(
...     ["generate", "--page", "getting-started", "--output-dir", "dist"]
... )  # doctest: +SKIP
"""

from __future__ import annotations

import dataclasses as dc
import logging
import os
import subprocess
import sys
import typing as typ
from pathlib import Path

import cyclopts
from cyclopts import App, Parameter

from .bump import bump_latest_release_metadata
from .config import load_site_config
from .deploy import (
    DEFAULT_CONFIG_PATH,
    CredentialError,
    apply_stack,
    init_stack,
    plan_stack,
    preflight_stack,
    resolve_credentials,
)
from .releases import GitHubReleaseClient
from .site_build import (
    DEFAULT_DOC_WORKERS,
    GenerateRequest,
    PagesUsageError,
    build_sites,
)

if typ.TYPE_CHECKING:
    from .releases import ReleaseInfo

DEFAULT_CONFIG = Path("config/pages.yaml")

_log = logging.getLogger(__name__)


app = App(name="pages", config=cyclopts.config.Env("INPUT_", command=False))  # type: ignore[unknown-argument]


@Parameter(name="*")
@dc.dataclass(frozen=True, slots=True)
class GenerateOptions:
    """``pages generate``'s flags, with the ``INPUT_*`` variables that set them.

    The fields are flattened into the command's own flags, so ``--page``,
    ``--site``, and the rest keep their names. They mirror
    :class:`~df12_pages.site_build.GenerateRequest` field for field, and
    :meth:`to_request` hands them over, so the build never sees the command
    line.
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

    def to_request(self) -> GenerateRequest:
        """Return the build request these options describe."""
        return GenerateRequest(**dc.asdict(self))


_DEFAULT_OPTIONS = GenerateOptions()


@app.command(help="Generate static HTML documentation pages from Markdown.")
def generate(
    *,
    config: typ.Annotated[
        Path, Parameter(help="Path to site config", env_var="INPUT_CONFIG")
    ] = DEFAULT_CONFIG,
    options: GenerateOptions = _DEFAULT_OPTIONS,
) -> None:
    """Generate documentation pages for the requested site configuration.

    Parameters
    ----------
    config : Path, optional
        Path to the ``pages.yaml`` configuration file (overridable via
        ``INPUT_CONFIG``).
    options : GenerateOptions, optional
        Which page or sites to render, single-page overrides, and the worker
        count; each field is a flag of its own, such as ``--page`` or
        ``--all-sites``.

    Returns
    -------
    None
        Writes rendered artifacts and logs the generated paths.

    Raises
    ------
    PagesUsageError
        If the request combines options the generator cannot honour, as
        :meth:`GenerateRequest.validate` describes, or names an unknown
        sub-site.
    ValueError
        If ``source_url`` or ``output_dir`` overrides are supplied when more
        than one page is requested, or a named page does not exist.
    """
    request = options.to_request()
    request.validate()
    site_config = load_site_config(config)
    build_sites(site_config, request, _github_token())


def _github_token() -> str | None:
    """Return the GitHub token for commit-date lookups, read at the boundary."""
    return os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")


@app.command(help="Record the latest GitHub release tag for each configured page.")
def bump(
    *,
    config: typ.Annotated[
        Path, Parameter(help="Path to site config", env_var="INPUT_CONFIG")
    ] = DEFAULT_CONFIG,
    github_token: typ.Annotated[
        str | None,
        Parameter(
            help="Optional GitHub token (falls back to GITHUB_TOKEN)",
            env_var="INPUT_GITHUB_TOKEN",
        ),
    ] = None,
    github_api_url: typ.Annotated[
        str,
        Parameter(
            help="Override the GitHub API base URL", env_var="INPUT_GITHUB_API_URL"
        ),
    ] = GitHubReleaseClient.default_api_base,
) -> None:
    """Update page configs with the latest GitHub release tags.

    Parameters
    ----------
    config : Path, optional
        Path to the site configuration file; defaults to ``config/pages.yaml``
        and can be overridden via ``INPUT_CONFIG``.
    github_token : str or None, optional
        GitHub token for authenticated release queries. If ``None``, the
        function falls back to ``GITHUB_TOKEN`` or ``GH_TOKEN`` environment
        variables before making unauthenticated requests.
    github_api_url : str, optional
        Base URL for the GitHub API, defaulting to ``https://api.github.com``;
        override when targeting GitHub Enterprise (``INPUT_GITHUB_API_URL``).

    Returns
    -------
    None
        Releases are recorded in-place within the configuration file and a
        list of updated pages is printed to stdout.
    """
    token = github_token or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    client = GitHubReleaseClient(token=token, api_base=github_api_url)
    results = bump_latest_release_metadata(config_path=config, client=client)
    for page_key, release in sorted(results.items()):
        print(f"{page_key}: {_release_label(release)}")


def _release_label(release: ReleaseInfo | None) -> str:
    """Describe a recorded release as ``bump`` reports it."""
    if not release:
        return "no releases found"
    if release.published_at:
        return f"{release.tag_name} ({release.published_at})"
    return release.tag_name


@app.command(help="Check the stored deploy credentials with their issuers.")
def preflight(
    *,
    config_path: typ.Annotated[
        Path,
        Parameter(
            help="Where credentials are stored (TOML)",
            env_var="DF12_CONFIG_FILE",
        ),
    ] = DEFAULT_CONFIG_PATH,
) -> None:
    """Report whether each deploy credential is live and when it expires.

    Runs the same check that ``init``, ``plan``, and ``apply`` run first,
    without touching OpenTofu or the backend bucket, and without writing
    the config file.

    Parameters
    ----------
    config_path : Path, optional
        TOML file holding the credentials; defaults to
        ``~/.config/df12-www/config.toml`` (overridable via
        ``DF12_CONFIG_FILE``).

    Raises
    ------
    CredentialError
        If the credentials are missing, or an issuer rejects one.
    """
    preflight_stack(config_path=config_path)


@app.command(help="Initialize OpenTofu backend and providers with managed creds.")
def init(  # noqa: PLR0913  FIXME: bundle credentials into CredentialsInput dataclass
    *,
    config_path: typ.Annotated[
        Path,
        Parameter(
            help="Where to store credentials (TOML)",
            env_var="DF12_CONFIG_FILE",
        ),
    ] = DEFAULT_CONFIG_PATH,
    aws_access_key_id: str | None = None,
    aws_secret_access_key: str | None = None,
    scw_access_key: str | None = None,
    scw_secret_key: str | None = None,
    cloudflare_api_token: str | None = None,
    github_token: str | None = None,
    region: str | None = None,
    s3_endpoint: str | None = None,
    save: bool = True,
    preflight: bool = True,
) -> None:
    """Initialize OpenTofu backend and bootstrap the backend bucket.

    Parameters
    ----------
    config_path : Path, optional
        TOML file used to load and persist credentials; defaults to
        ``~/.config/df12-www/config.toml`` (overridable via
        ``DF12_CONFIG_FILE``).
    aws_access_key_id : str or None, optional
        AWS/Scaleway access key (highest priority over env and stored).
    aws_secret_access_key : str or None, optional
        AWS/Scaleway secret key (highest priority over env and stored).
    scw_access_key : str or None, optional
        Scaleway-specific access key (highest priority).
    scw_secret_key : str or None, optional
        Scaleway-specific secret key (highest priority).
    cloudflare_api_token : str or None, optional
        Cloudflare API token (highest priority).
    github_token : str or None, optional
        GitHub personal access token (highest priority).
    region : str or None, optional
        AWS/Scaleway region (highest priority).
    s3_endpoint : str or None, optional
        S3-compatible endpoint URL (highest priority).
    save : bool, optional
        Persist resolved credentials back to *config_path* when ``True``.
    preflight : bool, optional
        Check the credentials with their issuers before running OpenTofu
        when ``True`` (default); ``--no-preflight`` skips the check.

    Raises
    ------
    CredentialError
        If neither CLI arguments nor the environment nor the stored config
        can supply an AWS access key and secret key, or the pre-flight
        finds a credential that its issuer rejects.
    FileNotFoundError
        If the ``tofu`` or ``aws`` binary is not found on ``PATH``.
    subprocess.CalledProcessError
        If ``tofu init`` or the bucket bootstrap command exits non-zero.
    """
    creds = resolve_credentials(
        config_path=config_path,
        aws_access_key_id=aws_access_key_id,
        aws_secret_access_key=aws_secret_access_key,
        scw_access_key=scw_access_key,
        scw_secret_key=scw_secret_key,
        cloudflare_api_token=cloudflare_api_token,
        github_token=github_token,
        region=region,
        s3_endpoint=s3_endpoint,
        save=save,
    )
    init_stack(
        config_path=config_path,
        credentials=creds,
        save_credentials_flag=save,
        ensure_bucket=True,
        preflight=preflight,
    )


@app.command(help="Generate a plan using stored credentials.")
def plan(
    *,
    plan_file: typ.Annotated[
        Path, Parameter(help="Where to write the binary plan")
    ] = Path("plan.out"),
    config_path: typ.Annotated[
        Path,
        Parameter(
            help="Where to store credentials (TOML)",
            env_var="DF12_CONFIG_FILE",
        ),
    ] = DEFAULT_CONFIG_PATH,
    run_init: bool = True,
    destroy: bool = False,
    preflight: bool = True,
) -> None:
    """Generate an OpenTofu plan using stored credentials.

    Parameters
    ----------
    plan_file : Path, optional
        Output path for the binary plan file produced by ``tofu plan -out``.
        Defaults to ``plan.out`` in the current working directory.
    config_path : Path, optional
        TOML file used to load and persist credentials; defaults to
        ``~/.config/df12-www/config.toml`` (overridable via
        ``DF12_CONFIG_FILE``).
    run_init : bool, optional
        Run ``tofu init`` before planning when ``True`` (default).
    destroy : bool, optional
        Pass ``-destroy`` to ``tofu plan`` to produce a destroy plan.
    preflight : bool, optional
        Check the credentials with their issuers before running OpenTofu
        when ``True`` (default); ``--no-preflight`` skips the check.

    Raises
    ------
    CredentialError
        If stored credentials are missing or incomplete, or the pre-flight
        finds a credential that its issuer rejects.
    FileNotFoundError
        If the ``tofu`` or ``aws`` binary is not found on ``PATH``.
    subprocess.CalledProcessError
        If ``tofu plan`` or a prerequisite command exits non-zero.
    """
    plan_stack(
        plan_file=plan_file,
        config_path=config_path,
        run_init=run_init,
        destroy=destroy,
        preflight=preflight,
    )


@app.command(help="Apply changes using stored credentials.")
def apply(
    *,
    plan_file: typ.Annotated[
        Path | None, Parameter(help="Optional plan file to apply")
    ] = None,
    config_path: typ.Annotated[
        Path,
        Parameter(
            help="Where to store credentials (TOML)",
            env_var="DF12_CONFIG_FILE",
        ),
    ] = DEFAULT_CONFIG_PATH,
    run_init: bool = True,
    preflight: bool = True,
) -> None:
    """Apply infrastructure changes using stored credentials.

    Parameters
    ----------
    plan_file : Path or None, optional
        Pre-computed binary plan file to apply.  When ``None``, ``tofu
        apply`` is invoked with a ``-var-file`` argument instead.
    config_path : Path, optional
        TOML file used to load and persist credentials; defaults to
        ``~/.config/df12-www/config.toml`` (overridable via
        ``DF12_CONFIG_FILE``).
    run_init : bool, optional
        Run ``tofu init`` before applying when ``True`` (default).
    preflight : bool, optional
        Check the credentials with their issuers before running OpenTofu
        when ``True`` (default); ``--no-preflight`` skips the check.

    Raises
    ------
    CredentialError
        If stored credentials are missing or incomplete, or the pre-flight
        finds a credential that its issuer rejects.
    FileNotFoundError
        If the ``tofu`` or ``aws`` binary is not found on ``PATH``.
    subprocess.CalledProcessError
        If ``tofu apply`` or a prerequisite command exits non-zero.
    """
    apply_stack(
        plan_file=plan_file,
        config_path=config_path,
        run_init=run_init,
        preflight=preflight,
    )


_STDERR_DETAIL_LIMIT = 2000


def _describe_failed_command(exc: subprocess.CalledProcessError) -> str:
    """Return a short human-readable name for the command that failed."""
    match exc.cmd:
        case [exe, arg, *_]:
            return f"{Path(str(exe)).name} {arg}"
        case [exe]:
            return Path(str(exe)).name
        case cmd:
            return str(cmd)


#: The oldest interpreter that provides the free-threaded runtime the
#: generator's worker pool is built on.
MINIMUM_FREE_THREADED_PYTHON = (3, 15, 2)


def _gil_enabled() -> bool:
    """Return whether the running interpreter reports the GIL as enabled.

    ``sys._is_gil_enabled`` is a CPython implementation detail. It is absent
    on other runtimes and on CPython before 3.13, neither of which can be the
    free-threaded 3.15.2 runtime this application requires, so a missing probe
    counts as an enabled GIL rather than failing with ``AttributeError``.
    """
    probe = getattr(sys, "_is_gil_enabled", None)
    return True if probe is None else bool(probe())


def _is_free_threaded_cpython(
    implementation: str, version: tuple[int, ...], *, gil_enabled: bool
) -> bool:
    """Whether the runtime is free-threaded CPython 3.15.2 or newer, GIL off."""
    supported = implementation == "cpython"
    supported = supported and version >= MINIMUM_FREE_THREADED_PYTHON
    return supported and not gil_enabled


def _require_free_threaded_cpython(
    *,
    implementation: str,
    version: tuple[int, ...],
    gil_enabled: bool,
) -> None:
    """Reject an interpreter that cannot run the generator's worker pool.

    The decision is a function of the three runtime facts the caller passes in,
    so the supported boundary can be exercised without re-launching Python.

    Parameters
    ----------
    implementation : str
        Value of ``sys.implementation.name`` for the running interpreter.
    version : tuple of int
        Interpreter version components, major first.
    gil_enabled : bool
        Whether the interpreter reports the GIL as enabled.

    Raises
    ------
    SystemExit
        With installation guidance when the interpreter is not free-threaded
        CPython 3.15.2 or newer.
    """
    if not _is_free_threaded_cpython(implementation, version, gil_enabled=gil_enabled):
        message = (
            "pages requires free-threaded CPython 3.15.2 or newer with the GIL "
            "disabled. Run 'uv python install' and 'uv sync --locked' from the "
            "checkout and unset PYTHON_GIL."
        )
        raise SystemExit(message)


def main() -> None:
    """Invoke the Cyclopts application that powers the `pages` console command.

    Expected operational failures (a subprocess exiting non-zero, a missing
    binary, or unresolvable credentials) are reported as a single-line error
    message rather than a traceback.  When the failed subprocess captured
    its stderr (as the backend-bucket bootstrap does), a bounded excerpt is
    relayed first so the diagnostic is not lost; otherwise the subprocess
    has already written its diagnostics to the terminal.

    Parameters
    ----------
    None

    Returns
    -------
    None
        This function executes for its side effects of parsing CLI arguments
        and running the requested subcommand.

    Raises
    ------
    SystemExit
        With installation guidance when the interpreter is not free-threaded
        CPython 3.15.2 or newer, with the subprocess's exit status when a
        command fails, or with ``1`` for missing binaries and credential
        errors.

    Examples
    --------
    >>> main()  # doctest: +SKIP
    """
    # Surface the generator's progress and timing records on stderr, leaving
    # stdout for the machine-readable "wrote ..." paths.
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    _require_free_threaded_cpython(
        implementation=sys.implementation.name,
        version=sys.version_info[:3],
        gil_enabled=_gil_enabled(),
    )
    try:
        app()
    except _REPORTED_FAILURES as exc:
        raise SystemExit(_report_failure(exc)) from None


#: Failures ``main`` reports as one error line rather than a traceback.
_REPORTED_FAILURES = (
    PagesUsageError,
    subprocess.CalledProcessError,
    FileNotFoundError,
    CredentialError,
)


def _report_failure(exc: Exception) -> int:
    """Print an expected failure as one error line and return its exit status.

    A failed subprocess's captured stderr, when there is any, is relayed first
    in a bounded excerpt, and its exit status is kept; every other reported
    failure exits with status 1.
    """
    if isinstance(exc, subprocess.CalledProcessError):
        detail = (exc.stderr or "").strip()
        if detail:
            print(detail[:_STDERR_DETAIL_LIMIT], file=sys.stderr)
        print(
            f"error: {_describe_failed_command(exc)} exited with "
            f"status {exc.returncode}",
            file=sys.stderr,
        )
        return exc.returncode or 1
    print(f"error: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover - manual invocation helper
    main()
