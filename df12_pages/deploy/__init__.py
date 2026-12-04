"""Deploy pipeline: credential management, backend bootstrap, OpenTofu orchestration.

This package powers the ``pages preflight|init|plan|apply`` sub-commands.
It is split into these submodules:

* :mod:`._credentials` — loading, resolving, and persisting credentials.
* :mod:`._backend` — backend config, HCL rendering, and temporary file helpers.
* :mod:`._preflight` — choosing which credentials a deploy uses and asking
  each one's issuer whether it is still live and when it expires, with
  :mod:`._http`, :mod:`._verdicts`, and :mod:`._issuers` beneath it.
* :mod:`._report` — the operator's wording for each check.

``ensure_backend_bucket``, ``preflight_credentials``, ``run_tofu``, and the
``*_stack`` orchestration functions live in this module so that test monkeypatching via
``monkeypatch.setattr(deploy, ...)`` affects all callers without needing to
patch submodule references.

The ``subprocess`` standard-library module is also exposed at package level so
that tests can patch ``deploy.subprocess.run`` directly.
"""

from __future__ import annotations

import contextlib
import dataclasses as dc
import json
import logging
import shutil
import subprocess
import typing as typ
from pathlib import Path

from ._backend import (
    BackendConfig,
    DeployConfig,
    _format_hcl_value,
    _is_hcl_bool,
    _is_hcl_null,
    _is_hcl_number,
    _load_config,
    _materialize_backend_file,
    _materialize_tfvars,
    _resolve_backend,
)
from ._credentials import (
    _TEMP_FILE_MODE,
    DEFAULT_CONFIG_PATH,
    CredentialError,
    CredentialSet,
    build_env,
    resolve_credentials,
    save_credentials,
)
from ._preflight import (
    CheckContext,
    CheckOutcome,
    CheckReason,
    CredentialCheck,
    DeploySite,
    ExpiryPolicy,
    check_credentials,
    live_check_context,
)
from ._report import describe_check, rejection_message

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import datetime as dt

logger = logging.getLogger(__name__)

_REPORT_LEVELS = {
    CheckOutcome.VALID: logging.INFO,
    CheckOutcome.EXPIRING: logging.WARNING,
    CheckOutcome.UNVERIFIED: logging.WARNING,
    CheckOutcome.REJECTED: logging.ERROR,
}


def preflight_credentials(
    creds: CredentialSet,
    site: DeploySite,
    ctx: CheckContext,
    *,
    backend: BackendConfig | None = None,
) -> list[CredentialCheck]:
    """Ask the issuers about the deploy credentials, over HTTP, and stop on a rejection.

    Every check is logged, one line per credential: a live credential at
    ``INFO``, an approaching expiry or an unverifiable credential at
    ``WARNING``, and a rejected one at ``ERROR``. Only a rejection stops the
    deploy; a check that could not be completed leaves the decision to the
    command that follows.

    Parameters
    ----------
    creds : CredentialSet
        Resolved credentials, after fallbacks.
    site : DeploySite
        The ``[site]`` settings that decide which credentials are checked.
    ctx : CheckContext
        The HTTP client that asks the issuers, and the expiry policy.
    backend : BackendConfig or None, optional
        The resolved state backend, whose key is checked too when the state
        lives in Scaleway Object Storage.

    Returns
    -------
    list[CredentialCheck]
        The checks, when none was rejected.

    Raises
    ------
    CredentialError
        If an issuer reports a credential expired, disabled, or invalid.
    """
    checks = check_credentials(creds, site, ctx, backend=backend)
    _report_checks(checks, now=ctx.expiry.now)
    _refuse_rejections(checks)
    return checks


def _report_checks(checks: cabc.Iterable[CredentialCheck], *, now: dt.datetime) -> None:
    """Log each check at the level its verdict warrants."""
    for check in checks:
        logger.log(_REPORT_LEVELS[check.outcome], "%s", describe_check(check, now=now))


def _refuse_rejections(checks: cabc.Iterable[CredentialCheck]) -> None:
    """Raise :class:`CredentialError` naming every credential an issuer rejected."""
    message = rejection_message(checks)
    if message is not None:
        raise CredentialError(message)


def ensure_backend_bucket(
    backend: BackendConfig, env: dict[str, str], *, aws_exe: str | None = None
) -> None:
    """Create the backend bucket if it doesn't already exist.

    Parameters
    ----------
    backend : BackendConfig
        Backend configuration identifying the bucket and region.
    env : dict[str, str]
        Environment variables passed to the ``aws`` CLI subprocess.
    aws_exe : str or None, optional
        Explicit path to the ``aws`` CLI binary.  When ``None``, the binary
        is located via :func:`shutil.which`.

    Raises
    ------
    FileNotFoundError
        If the ``aws`` CLI binary cannot be found.
    subprocess.CalledProcessError
        If the ``head-bucket`` check fails for a reason other than a missing
        bucket (i.e. the stderr does not contain ``nosuchbucket``,
        ``not found``, or ``404``).
    """
    cmd = aws_exe or shutil.which("aws")
    if not cmd:
        msg = "aws CLI is required to manage the backend bucket"
        raise FileNotFoundError(msg)

    base = [cmd]
    endpoint = backend.endpoint or env.get("AWS_S3_ENDPOINT")
    if endpoint:
        base += ["--endpoint-url", endpoint]
    base += ["--region", backend.region, "s3api"]

    def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
        """Run an ``aws s3api`` command with the shared base arguments."""
        return subprocess.run(  # noqa: S603
            base + args,
            check=True,
            env=env,
            text=True,
            capture_output=True,
        )

    try:
        _run(["head-bucket", "--bucket", backend.bucket])
        return  # noqa: TRY300 -- early return is clearer than else-after-try here
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").lower()
        # Treat empty stderr as a missing-bucket signal; only re-raise when
        # stderr clearly indicates a different error (permission denied, etc.).
        bucket_present = stderr and not (
            "nosuchbucket" in stderr or "not found" in stderr or "404" in stderr
        )
        if bucket_present:
            raise
        _run(
            [
                "create-bucket",
                "--bucket",
                backend.bucket,
                "--create-bucket-configuration",
                f"LocationConstraint={backend.region}",
            ]
        )


def run_tofu(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Invoke OpenTofu with the provided arguments and environment.

    Parameters
    ----------
    args : list[str]
        Command-line arguments appended after the ``tofu`` binary name.
    env : dict[str, str]
        Full environment mapping passed to the subprocess.

    Returns
    -------
    subprocess.CompletedProcess[str]
        The completed process result.

    Raises
    ------
    FileNotFoundError
        If the ``tofu`` binary cannot be found on ``PATH``.
    subprocess.CalledProcessError
        If ``tofu`` exits with a non-zero return code.
    """
    tofu = shutil.which("tofu")
    if not tofu:
        msg = "tofu binary not found on PATH"
        raise FileNotFoundError(msg)
    return subprocess.run(  # noqa: S603
        [tofu, *args],
        check=True,
        env=env,
        text=True,
    )


def _state_has_resources(state: dict[str, typ.Any]) -> bool:
    """Whether a parsed state document records any managed resources."""
    if state.get("resources"):
        return True
    # Malformed entries are treated as holding resources so that an
    # uninterpretable state document is never judged discardable.
    modules = state.get("modules") or []
    if not isinstance(modules, list):
        return True
    return any(
        not isinstance(module, dict) or module.get("resources") for module in modules
    )


def _load_json_dict(path: Path) -> dict[str, typ.Any] | None:
    """Parse *path* as JSON, returning the document or ``None`` if not a dict."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    return data if isinstance(data, dict) else None


def _local_state_blocks_discard(root: Path) -> bool:
    """Whether a root ``terraform.tfstate`` prevents discarding the cache."""
    local_state = root / "terraform.tfstate"
    if not local_state.exists():
        return False
    state = _load_json_dict(local_state)
    return state is None or _state_has_resources(state)


def _cached_backend_is_discardable(workdir: Path | None = None) -> bool:
    """Whether the cached backend record is a stale local backend safe to drop."""
    root = workdir or Path.cwd()
    cache_path = root / ".terraform" / "terraform.tfstate"
    if not cache_path.exists():
        return False
    cached = _load_json_dict(cache_path)
    if cached is None:
        return False
    # Discard only a `local` backend record with the default state path,
    # no resources in the cached state, and no root terraform.tfstate
    # holding resources.  Any other drift — including an unreadable
    # cache — keeps tofu's backend-change safety check so that real
    # backend moves still demand an explicit migration decision.
    backend = cached.get("backend") or {}
    if backend.get("type") != "local" or (backend.get("config") or {}).get("path"):
        return False
    if _state_has_resources(cached):
        return False
    return not _local_state_blocks_discard(root)


def _run_tofu_init(
    materialized_backend: Path, materialized_tfvars: Path, env: dict[str, str]
) -> None:
    """Run ``tofu init``, discarding a provably stale local backend record."""
    args = ["init"]
    # The backend config is rendered fresh from the TOML config on every
    # run, so a cached local-backend record holding no state can be
    # discarded via -reconfigure; any other drift keeps tofu's
    # backend-change check so that real backend moves still demand an
    # explicit migration decision.
    if _cached_backend_is_discardable():
        args.append("-reconfigure")
    args += [
        "-backend-config",
        str(materialized_backend),
        "-var-file",
        str(materialized_tfvars),
    ]
    run_tofu(args, env=env)
    return  # noqa: PLR1711 -- explicit success return requested by review


@dc.dataclass(frozen=True, slots=True)
class CredentialSource:
    """Where a stack command's credentials come from, and how they are vetted.

    Attributes
    ----------
    config_path : Path
        The TOML config file holding the backend, site, and stored credentials.
    credentials : CredentialSet or None
        Pre-resolved credentials; when ``None`` they are merged from the
        environment and the config file.
    save : bool
        Persist the credentials back to *config_path* before the backend
        bucket or OpenTofu is touched. With ``preflight`` set, the save
        follows the check, so a credential an issuer rejects is never
        stored; with it cleared, nothing is checked and the credentials are
        saved as resolved.
    preflight : bool
        Check the credentials with their issuers, via
        :func:`preflight_credentials`, before they are saved and before the
        backend bucket or OpenTofu is touched.
    ctx : CheckContext or None
        The HTTP client and expiry policy for the check; ``None`` means a
        deploy's live context, from
        :func:`~df12_pages.deploy._preflight.live_check_context`.
    """

    config_path: Path = DEFAULT_CONFIG_PATH
    credentials: CredentialSet | None = None
    save: bool = True
    preflight: bool = True
    ctx: CheckContext | None = None


@dc.dataclass(frozen=True, slots=True)
class _StackRun:
    """The environment and temporary files one OpenTofu command runs with."""

    backend: BackendConfig
    env: dict[str, str]
    backend_file: Path
    tfvars_file: Path


def _resolve(source: CredentialSource) -> tuple[DeployConfig, CredentialSet]:
    """Load the config and resolve the credentials, writing nothing."""
    deploy_config = _load_config(source.config_path)
    creds = source.credentials or resolve_credentials(
        config_path=source.config_path, config=deploy_config, save=False
    )
    return deploy_config, creds


def _vet(
    source: CredentialSource, deploy_config: DeployConfig, creds: CredentialSet
) -> list[CredentialCheck]:
    """Ask the issuers, over HTTP, about every credential this config's deploy uses."""
    backend = _resolve_backend(deploy_config.backend, creds)
    ctx = source.ctx or live_check_context()
    site = DeploySite.from_mapping(deploy_config.site)
    return preflight_credentials(creds, site, ctx, backend=backend)


@contextlib.contextmanager
def _stack_run(source: CredentialSource) -> cabc.Iterator[_StackRun]:
    """Resolve, vet, and save the credentials, then set up one OpenTofu command.

    Each temporary file is registered for removal as soon as it exists, so a
    failure while writing the next one still removes it.
    """
    deploy_config, creds = _resolve(source)
    if source.preflight:
        _vet(source, deploy_config, creds)
    if source.save:
        save_credentials(creds, path=source.config_path, existing=deploy_config)
    backend = _resolve_backend(deploy_config.backend, creds)
    env = build_env(
        creds, backend_region=backend.region, backend_endpoint=backend.endpoint
    )
    with contextlib.ExitStack() as cleanup:
        backend_file = _materialize_backend_file(backend, creds)
        cleanup.callback(backend_file.unlink, missing_ok=True)
        tfvars_file = _materialize_tfvars(deploy_config.site, creds)
        cleanup.callback(tfvars_file.unlink, missing_ok=True)
        yield _StackRun(backend, env, backend_file, tfvars_file)


def preflight_stack(
    source: CredentialSource | None = None,
) -> tuple[DeployConfig, CredentialSet]:
    """Load the config and resolve the credentials a stack command would use.

    A query: it makes no request and writes nothing, whatever *source* says
    about ``save`` or ``preflight``.

    Parameters
    ----------
    source : CredentialSource or None, optional
        Where the credentials come from; defaults to the default config file.

    Returns
    -------
    tuple[DeployConfig, CredentialSet]
        The parsed config and the resolved credentials.

    Raises
    ------
    CredentialError
        If required AWS/Scaleway credentials cannot be resolved.
    """
    return _resolve(source or CredentialSource())


def check_stack_credentials(
    source: CredentialSource | None = None,
) -> list[CredentialCheck]:
    """Ask each issuer, over HTTP, about the credentials a stack command would use.

    The credentials are resolved by :func:`preflight_stack` and checked with
    the source's :class:`CheckContext`, or a live one, whatever the source
    says about ``preflight``. Each check is logged. The issuers are asked; the
    config file is never written.

    Parameters
    ----------
    source : CredentialSource or None, optional
        Where the credentials come from, and the check context to use;
        defaults to the default config file and a live context.

    Returns
    -------
    list[CredentialCheck]
        The checks, when none was rejected.

    Raises
    ------
    CredentialError
        If required AWS/Scaleway credentials cannot be resolved, or an issuer
        rejects one.
    """
    checked = source or CredentialSource()
    deploy_config, creds = preflight_stack(checked)
    return _vet(checked, deploy_config, creds)


def init_stack(
    source: CredentialSource | None = None, *, ensure_bucket: bool = True
) -> None:
    """Initialize the OpenTofu backend and providers using managed credentials.

    Parameters
    ----------
    source : CredentialSource or None, optional
        Where the credentials come from and whether they are vetted first;
        defaults to the default config file, saved and vetted.
    ensure_bucket : bool, optional
        Call :func:`ensure_backend_bucket` before running ``tofu init`` when
        ``True``.

    Raises
    ------
    CredentialError
        If required AWS/Scaleway credentials cannot be resolved, or the
        pre-flight finds one that its issuer rejects.
    FileNotFoundError
        If the ``tofu`` or ``aws`` binary is not found on ``PATH``.
    subprocess.CalledProcessError
        If any subprocess exits with a non-zero return code.
    """
    with _stack_run(source or CredentialSource()) as run:
        if ensure_bucket:
            ensure_backend_bucket(run.backend, run.env)
        _run_tofu_init(run.backend_file, run.tfvars_file, run.env)


def plan_stack(
    source: CredentialSource | None = None,
    *,
    plan_file: Path = Path("plan.out"),
    run_init: bool = True,
    destroy: bool = False,
) -> None:
    """Generate an OpenTofu plan using managed credentials.

    Parameters
    ----------
    source : CredentialSource or None, optional
        Where the credentials come from and whether they are vetted first;
        defaults to the default config file, saved and vetted.
    plan_file : Path, optional
        Output path for the binary plan file written by ``tofu plan -out``.
    run_init : bool, optional
        Run ``tofu init`` before planning when ``True``.
    destroy : bool, optional
        Pass ``-destroy`` to ``tofu plan`` when ``True``.

    Raises
    ------
    CredentialError
        If required AWS/Scaleway credentials cannot be resolved, or the
        pre-flight finds one that its issuer rejects.
    FileNotFoundError
        If the ``tofu`` or ``aws`` binary is not found on ``PATH``.
    subprocess.CalledProcessError
        If any subprocess exits with a non-zero return code.
    """
    with _stack_run(source or CredentialSource()) as run:
        ensure_backend_bucket(run.backend, run.env)
        if run_init:
            _run_tofu_init(run.backend_file, run.tfvars_file, run.env)
        plan_args = [
            "plan",
            "-destroy" if destroy else None,
            "-var-file",
            str(run.tfvars_file),
            "-out",
            str(plan_file),
        ]
        run_tofu([arg for arg in plan_args if arg is not None], env=run.env)


def apply_stack(
    source: CredentialSource | None = None,
    *,
    plan_file: Path | None = None,
    run_init: bool = True,
) -> None:
    """Apply infrastructure changes using managed credentials.

    Parameters
    ----------
    source : CredentialSource or None, optional
        Where the credentials come from and whether they are vetted first;
        defaults to the default config file, saved and vetted.
    plan_file : Path or None, optional
        Pre-computed plan file to apply.  When ``None``, ``tofu apply`` is
        invoked with a ``-var-file`` argument instead.
    run_init : bool, optional
        Run ``tofu init`` before applying when ``True``.

    Raises
    ------
    CredentialError
        If required AWS/Scaleway credentials cannot be resolved, or the
        pre-flight finds one that its issuer rejects.
    FileNotFoundError
        If the ``tofu`` or ``aws`` binary is not found on ``PATH``.
    subprocess.CalledProcessError
        If any subprocess exits with a non-zero return code.
    """
    with _stack_run(source or CredentialSource()) as run:
        ensure_backend_bucket(run.backend, run.env)
        if run_init:
            _run_tofu_init(run.backend_file, run.tfvars_file, run.env)
        if plan_file:
            args = ["apply", str(plan_file)]
        else:
            args = ["apply", "-var-file", str(run.tfvars_file)]
        run_tofu(args, env=run.env)


__all__ = [
    "DEFAULT_CONFIG_PATH",
    "_TEMP_FILE_MODE",
    "BackendConfig",
    "CheckContext",
    "CheckOutcome",
    "CheckReason",
    "CredentialCheck",
    "CredentialError",
    "CredentialSet",
    "CredentialSource",
    "DeployConfig",
    "DeploySite",
    "ExpiryPolicy",
    "_format_hcl_value",
    "_is_hcl_bool",
    "_is_hcl_null",
    "_is_hcl_number",
    "_load_config",
    "_materialize_backend_file",
    "_materialize_tfvars",
    "_resolve_backend",
    "apply_stack",
    "build_env",
    "check_stack_credentials",
    "ensure_backend_bucket",
    "init_stack",
    "plan_stack",
    "preflight_credentials",
    "preflight_stack",
    "resolve_credentials",
    "run_tofu",
    "save_credentials",
    "subprocess",
]
