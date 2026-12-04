"""The ``pages preflight|init|plan|apply`` commands.

These wrap the deploy pipeline in :mod:`df12_pages.deploy` for the command
line. :mod:`df12_pages.cli` registers them on the ``pages`` application.

The options the commands share are dataclasses flattened into the command's
own flags by ``Parameter(name="*")``, so ``--config-path``, ``--no-preflight``,
and the credential overrides keep their flat names while each command takes
only the arguments that are its own.
"""

from __future__ import annotations

import dataclasses as dc
import typing as typ
from pathlib import Path

from cyclopts import Parameter

from .deploy import (
    DEFAULT_CONFIG_PATH,
    CredentialSet,
    CredentialSource,
    apply_stack,
    check_stack_credentials,
    init_stack,
    plan_stack,
    resolve_credentials,
)

ConfigPath = typ.Annotated[
    Path,
    Parameter(help="Where to store credentials (TOML)", env_var="DF12_CONFIG_FILE"),
]


@Parameter(name="*")
@dc.dataclass(frozen=True, slots=True)
class StackOptions:
    """Options every OpenTofu-running command shares."""

    config_path: ConfigPath = DEFAULT_CONFIG_PATH
    """TOML file used to load and persist credentials."""

    preflight: bool = True
    """Check the credentials with their issuers before saving them and before
    running OpenTofu; ``--no-preflight`` skips the check, and then the
    credentials are saved unchecked if saving is enabled."""

    def source(
        self, *, credentials: CredentialSet | None = None, save: bool = True
    ) -> CredentialSource:
        """Return the credential source these options describe."""
        return CredentialSource(
            config_path=self.config_path,
            credentials=credentials,
            save=save,
            preflight=self.preflight,
        )


@Parameter(name="*")
@dc.dataclass(frozen=True, slots=True)
class CredentialOverrides:
    """Credentials given on the command line, which outrank the environment."""

    aws_access_key_id: str | None = None
    """AWS/Scaleway access key."""

    aws_secret_access_key: str | None = None
    """AWS/Scaleway secret key."""

    scw_access_key: str | None = None
    """Scaleway-specific access key."""

    scw_secret_key: str | None = None
    """Scaleway-specific secret key."""

    cloudflare_api_token: str | None = None
    """Cloudflare API token."""

    github_token: str | None = None
    """GitHub personal access token."""

    region: str | None = None
    """AWS/Scaleway region."""

    s3_endpoint: str | None = None
    """S3-compatible endpoint URL."""

    save: bool = True
    """Persist the resolved credentials to the config file: after the
    pre-flight passes, or, with ``--no-preflight``, unchecked as resolved."""

    def resolve(self, config_path: Path) -> CredentialSet:
        """Merge these overrides with the environment and the stored config.

        Nothing is written here. When ``save`` is set, the stack writes the
        credentials later: after the pre-flight passes, so a rejected one is
        never stored, or, with ``--no-preflight``, unchecked as resolved.
        """
        return resolve_credentials(
            config_path=config_path,
            aws_access_key_id=self.aws_access_key_id,
            aws_secret_access_key=self.aws_secret_access_key,
            scw_access_key=self.scw_access_key,
            scw_secret_key=self.scw_secret_key,
            cloudflare_api_token=self.cloudflare_api_token,
            github_token=self.github_token,
            region=self.region,
            s3_endpoint=self.s3_endpoint,
            save=False,
        )


def preflight(*, config_path: ConfigPath = DEFAULT_CONFIG_PATH) -> None:
    """Report whether each deploy credential is live and when it expires.

    Asks each issuer over HTTP, as ``init``, ``plan``, and ``apply`` do
    before they save the credentials, without touching OpenTofu or the
    backend bucket, and without writing the config file.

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
    check_stack_credentials(CredentialSource(config_path=config_path))


_STACK_OPTIONS = StackOptions()
_NO_OVERRIDES = CredentialOverrides()


def init(
    *,
    overrides: CredentialOverrides = _NO_OVERRIDES,
    options: StackOptions = _STACK_OPTIONS,
) -> None:
    """Initialize OpenTofu backend and bootstrap the backend bucket.

    Parameters
    ----------
    overrides : CredentialOverrides, optional
        Credentials from the command line, which take priority over the
        environment and the stored config, and whether to save them.
    options : StackOptions, optional
        The config file and whether to run the credential pre-flight.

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
    creds = overrides.resolve(options.config_path)
    init_stack(options.source(credentials=creds, save=overrides.save))


def plan(
    *,
    plan_file: typ.Annotated[
        Path, Parameter(help="Where to write the binary plan")
    ] = Path("plan.out"),
    run_init: bool = True,
    destroy: bool = False,
    options: StackOptions = _STACK_OPTIONS,
) -> None:
    """Generate an OpenTofu plan using stored credentials.

    Parameters
    ----------
    plan_file : Path, optional
        Output path for the binary plan file produced by ``tofu plan -out``.
        Defaults to ``plan.out`` in the current working directory.
    run_init : bool, optional
        Run ``tofu init`` before planning when ``True`` (default).
    destroy : bool, optional
        Pass ``-destroy`` to ``tofu plan`` to produce a destroy plan.
    options : StackOptions, optional
        The config file and whether to run the credential pre-flight.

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
        options.source(),
        plan_file=plan_file,
        run_init=run_init,
        destroy=destroy,
    )


def apply(
    *,
    plan_file: typ.Annotated[
        Path | None, Parameter(help="Optional plan file to apply")
    ] = None,
    run_init: bool = True,
    options: StackOptions = _STACK_OPTIONS,
) -> None:
    """Apply infrastructure changes using stored credentials.

    Parameters
    ----------
    plan_file : Path or None, optional
        Pre-computed binary plan file to apply.  When ``None``, ``tofu
        apply`` is invoked with a ``-var-file`` argument instead.
    run_init : bool, optional
        Run ``tofu init`` before applying when ``True`` (default).
    options : StackOptions, optional
        The config file and whether to run the credential pre-flight.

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
    apply_stack(options.source(), plan_file=plan_file, run_init=run_init)


__all__ = [
    "CredentialOverrides",
    "StackOptions",
    "apply",
    "init",
    "plan",
    "preflight",
]
