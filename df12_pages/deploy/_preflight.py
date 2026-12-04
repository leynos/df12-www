"""Credential pre-flight checks for the deploy pipeline.

Before ``pages init|plan|apply`` hands credentials to the ``aws`` CLI and
OpenTofu, the pre-flight asks each issuing service whether the credential is
still good and when it expires. An expired key otherwise surfaces late and
obliquely: an expired Scaleway key makes the backend ``head-bucket`` check
fail with a bare ``403 Forbidden``, and a revoked Cloudflare token fails
part-way through a plan.

This module decides which credentials a deploy uses, and so which to check:
:func:`check_credentials` is its entry point. The work is split by reason to
change:

* :mod:`._http` is the HTTP client, injectable so the checks run offline.
* :mod:`._verdicts` holds the four verdicts and the expiry policy.
* :mod:`._issuers` speaks Scaleway IAM's and Cloudflare's protocols.
* :mod:`._report` words the checks for the operator.

:class:`CheckContext` pairs the HTTP client with the domain's
:class:`ExpiryPolicy`, and :func:`live_check_context` is where a deploy's
live client and clock are chosen; nothing beneath this module defaults
either. :class:`DeploySite` is the part of the ``[site]`` table the check
reads, parsed once at the configuration boundary.

The names a caller needs from all four are exported here.
"""

from __future__ import annotations

import dataclasses as dc
import datetime as dt
import typing as typ

from ._http import HttpGet, HttpResponse, urllib_get
from ._issuers import (
    CLOUDFLARE,
    CLOUDFLARE_API,
    CLOUDFLARE_LABEL,
    SCALEWAY,
    SCALEWAY_API,
    SCALEWAY_LABEL,
    check_cloudflare_token,
    check_scaleway_key,
)
from ._verdicts import (
    DEFAULT_WARN_WITHIN,
    CheckOutcome,
    CheckReason,
    CredentialCheck,
    ExpiryPolicy,
    classify_expiry,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from ._backend import BackendConfig
    from ._credentials import CredentialSet

SCALEWAY_BACKEND_LABEL = "Scaleway API key for the state backend"


@dc.dataclass(frozen=True, slots=True)
class CheckContext:
    """What a pre-flight run uses: an HTTP client and an expiry policy.

    Attributes
    ----------
    http_get : HttpGet
        The client that asks the issuers; a test supplies a fake.
    expiry : ExpiryPolicy
        The time of the check and the warning window.
    """

    http_get: HttpGet
    expiry: ExpiryPolicy


def live_check_context() -> CheckContext:
    """Return the context a real deploy checks with: the live client, and now.

    Calling this performs no request; the checks that use the context do.
    """
    return CheckContext(urllib_get, ExpiryPolicy(now=dt.datetime.now(dt.UTC)))


@dc.dataclass(frozen=True, slots=True)
class DeploySite:
    """The settings of the ``[site]`` table that decide which credentials to check.

    Each key override is ``None`` when the table lacks the key, and keeps an
    empty string when the table sets one, because the tfvars carry a present
    key whatever its value.

    Attributes
    ----------
    on_scaleway : bool
        Whether ``cloud_provider`` is Scaleway; OpenTofu defaults to AWS.
    scaleway_access_key, scaleway_secret_key : str or None
        The provider key the tfvars will carry in place of the resolved one.
    cloudflare_api_token : str or None
        The token the tfvars will carry in place of the resolved one.
    cloudflare_zone_id : str or None
        The deploy's zone, used to verify an account-owned token.
    """

    on_scaleway: bool = False
    scaleway_access_key: str | None = None
    scaleway_secret_key: str | None = None
    cloudflare_api_token: str | None = None
    cloudflare_zone_id: str | None = None

    @classmethod
    def from_mapping(cls, site: cabc.Mapping[str, typ.Any]) -> DeploySite:
        """Read the check's settings from a parsed ``[site]`` table.

        Examples
        --------
        >>> DeploySite.from_mapping({"cloud_provider": "Scaleway"}).on_scaleway
        True
        >>> DeploySite.from_mapping({"cloudflare_api_token": ""}).cloudflare_api_token
        ''
        """
        provider = str(site.get("cloud_provider") or "aws").strip().lower()
        zone_id = site.get("cloudflare_zone_id")
        return cls(
            on_scaleway=provider == "scaleway",
            scaleway_access_key=_present(site, "scaleway_access_key"),
            scaleway_secret_key=_present(site, "scaleway_secret_key"),
            cloudflare_api_token=_present(site, "cloudflare_api_token"),
            cloudflare_zone_id=str(zone_id) if zone_id else None,
        )


def _present(site: cabc.Mapping[str, typ.Any], key: str) -> str | None:
    """Return *key*'s value as text when the table has it, otherwise ``None``."""
    return str(site[key]) if site.get(key) is not None else None


def _first(override: str | None, resolved: str | None) -> str | None:
    """Return the ``[site]`` override when the table has one, else *resolved*."""
    return resolved if override is None else override


type _KeyPair = tuple[str | None, str | None]


def _provider_key(creds: CredentialSet, site: DeploySite) -> _KeyPair:
    """Return the Scaleway key the tfvars will carry: ``[site]``'s first."""
    return (
        _first(site.scaleway_access_key, creds.scw_access_key),
        _first(site.scaleway_secret_key, creds.scw_secret_key),
    )


def _scaleway_keys(
    creds: CredentialSet, site: DeploySite, backend: BackendConfig | None
) -> list[tuple[str, _KeyPair]]:
    """Name each distinct Scaleway key the deploy will use, provider's first.

    The provider authenticates with the key the tfvars carry, and a state
    backend in Scaleway Object Storage with the AWS-style pair; when the two
    are the same key it is checked once.
    """
    keys: list[tuple[str, _KeyPair]] = []
    if site.on_scaleway:
        keys.append((SCALEWAY_LABEL, _provider_key(creds, site)))
    if backend is not None and backend.on_scaleway:
        backend_key = (creds.aws_access_key_id, creds.aws_secret_access_key)
        if backend_key not in [key for _, key in keys]:
            keys.append((SCALEWAY_BACKEND_LABEL, backend_key))
    return keys


def _scaleway_checks(
    creds: CredentialSet,
    site: DeploySite,
    backend: BackendConfig | None,
    ctx: CheckContext,
) -> list[CredentialCheck]:
    """Check each Scaleway key the deploy will use, provider's first."""
    return [
        _scaleway_pair_check(label, pair, ctx)
        for label, pair in _scaleway_keys(creds, site, backend)
    ]


def _scaleway_pair_check(
    label: str, pair: _KeyPair, ctx: CheckContext
) -> CredentialCheck:
    """Check one key pair; one missing either half is reported, never sent."""
    access, secret = pair
    if not (access and secret):
        return CredentialCheck(label, SCALEWAY, CheckReason.NOT_CONFIGURED)
    check = check_scaleway_key(access, secret, ctx.http_get, ctx.expiry)
    return dc.replace(check, credential=label)


def _cloudflare_check(
    creds: CredentialSet, site: DeploySite, ctx: CheckContext
) -> CredentialCheck:
    """Check the Cloudflare token the tfvars will carry: ``[site]``'s first.

    The tfvars keep a ``[site]`` value whenever the key is present, even an
    empty one, so the same presence rule chooses the token checked here.
    """
    token = _first(site.cloudflare_api_token, creds.cloudflare_api_token)
    if not token:
        return CredentialCheck(CLOUDFLARE_LABEL, CLOUDFLARE, CheckReason.NOT_CONFIGURED)
    return check_cloudflare_token(
        token, site.cloudflare_zone_id, ctx.http_get, ctx.expiry
    )


def check_credentials(
    creds: CredentialSet,
    site: DeploySite,
    ctx: CheckContext,
    *,
    backend: BackendConfig | None = None,
) -> list[CredentialCheck]:
    """Ask each deploy credential's issuer about it, over HTTP.

    Each credential checked is the one the deploy will use. The provider's
    Scaleway key is checked when the site deploys to Scaleway: the
    ``[site]`` table's ``scaleway_access_key`` and ``scaleway_secret_key``,
    when it sets them, and otherwise the resolved pair. The backend's
    AWS-style pair is checked as a Scaleway key when the state lives in
    Scaleway Object Storage, unless it is the provider's key. The Cloudflare
    token is the ``[site]`` table's, when the table has the key, and
    otherwise the resolved credential.

    Parameters
    ----------
    creds : CredentialSet
        Resolved credentials, after fallbacks.
    site : DeploySite
        The ``[site]`` settings the check reads.
    ctx : CheckContext
        The HTTP client that asks the issuers, and the expiry policy; see
        :func:`live_check_context` for a deploy's.
    backend : BackendConfig or None, optional
        The resolved state backend; without it, no backend key is checked.

    Returns
    -------
    list[CredentialCheck]
        One check per credential, in a stable order.
    """
    checks = _scaleway_checks(creds, site, backend, ctx)
    checks.append(_cloudflare_check(creds, site, ctx))
    return checks


__all__ = [
    "CLOUDFLARE_API",
    "CLOUDFLARE_LABEL",
    "DEFAULT_WARN_WITHIN",
    "SCALEWAY_API",
    "SCALEWAY_BACKEND_LABEL",
    "SCALEWAY_LABEL",
    "CheckContext",
    "CheckOutcome",
    "CheckReason",
    "CredentialCheck",
    "DeploySite",
    "ExpiryPolicy",
    "HttpGet",
    "HttpResponse",
    "check_cloudflare_token",
    "check_credentials",
    "check_scaleway_key",
    "classify_expiry",
    "live_check_context",
    "urllib_get",
]
